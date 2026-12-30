"""Checks what design/hardware-engine.md says of the SQ-80's OS against the OS itself.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy python tests/test_firmware.py
"""
import hashlib
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "firmware"))
from firmware import (LOADING_TIME, MASTER_CLOCK, MIDI, MOD_WHEEL, PORTS, PROGRAM_SIZE, Scenario, Sq80,
                      factory_programs, load_library, reference_stream)

PITCH, PITCH_HIGH, VOLUME, CONTROL, TABLE, ENABLE, CONVERTER = 0x00, 0x20, 0x40, 0xa0, 0xc0, 0xe1, 0xe2
FILTER, RESONANCE, PAN, LEVEL = 0xf0, 0xe8, 0xd8, 0xb8

EDIT_BUFFER = 0x0d30

# A program of our own: LFO 1 and the mod wheel move the filter, and LFO 1 the pitch of oscillator 1.
ENVELOPE = bytes([126, 80, 60, 5, 20, 20, 15, 0, 0, 0])  # three levels, four times, velocity twice, keyboard
LFO = bytes([20, 0xc0 | 20, 0xc0 | 20, 0])  # frequency, two depths with no source, delay
OWN_PROGRAM = b"".join([
    b"OURS  ", 4 * ENVELOPE, 3 * LFO,
    bytes([36, 0, 0xf0, 4, 0, 0, 0x80 | 100, 0xff, 0, 0]),  # semitone, fine, sources, depths, wave, level, ...
    bytes([48, 8, 0xff, 0, 0, 5, 0x80 | 60, 0xff, 0, 0]),
    bytes([36, 0, 0xff, 0, 0, 0, 0, 0xff, 0, 0]),
    bytes([126, 60, 10, 0xb0, 20, 40, 0, 0, 0, 0, 0, 0, 0x8f, 0]),  # final level, cutoff, resonance, sources, ...
])
OSCILLATOR_1_LEVEL = 64

# The hashes of our scenarios' reference streams. A failure prints the new hash, which replaces the old one
# if the change to the oracle was meant.
NOTE_HASH = "684e7937e49deafd05812bbf283129f4283f39d6249063637d8d16bd2396a041"
CHORD_HASH = "add786a7bdde24c1c24f3479c2cd6d5df1ad835e4e300a9405e37baa1c34293f"

failures = 0
library = load_library()


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def play(keys, held=1.0, released=0.5, program=0):
    """Boots, holds the keys together, and returns the machine with the times of press and release."""
    machine = Sq80(library)
    machine.boot()
    if program:
        machine.send(MIDI, machine.now, [0xc0, program])
        machine.run_until(machine.now + 0.5)
    machine.finish_round()
    press = machine.now
    machine.send(MIDI, press, [byte for key in keys for byte in (0x90, key, 100)])
    machine.send(MIDI, press + held, [byte for key in keys for byte in (0x80, key, 0)])
    machine.run_until(press + held + released)
    return machine, press, press + held


def between(accesses, start, end):
    times = accesses["time"] / MASTER_CLOCK
    return accesses[(times >= start) & (times < end)]


def at(accesses, address):
    return accesses[accesses["address"] == address]


def interval(accesses):
    """The mean time between accesses, in milliseconds."""
    return np.diff(accesses["time"].astype(float)).mean() / MASTER_CLOCK * 1e3


machine, press, release = play([60])
displayed = bytes(machine.written("panel out")["value"])
check("the OS boots to its programs", b"INT1" in displayed and b"WARNING" not in displayed, displayed[-40:])

doc, dac = machine.written("doc"), machine.written("dac")
enabled = at(doc, ENABLE)["value"]
check("24 oscillators are enabled", len(enabled) > 0 and all((enabled >> 1 & 31) + 1 == 24), enabled)

held = between(doc, press + 0.1, release)
held_dac = between(dac, press + 0.1, release)
pass_time = interval(at(held, PITCH))
check("a pass takes about 12 ms", 11.9 < pass_time < 12.3, f"{pass_time:.3f} ms")
for name, accesses, steps in (("volume", at(held, VOLUME), 2), ("pan", at(held_dac, PAN), 2),
                              ("filter", at(held_dac, FILTER), 4), ("level", at(held_dac, LEVEL), 4),
                              ("resonance", at(held_dac, RESONANCE), 1)):
    ratio = pass_time / interval(accesses)
    check(f"{name} is written {steps} times a pass", abs(ratio - steps) < 0.05, f"{ratio:.3f}")

level = at(dac, LEVEL)
sounding = between(level, press + 0.1, release)["value"]
released = between(level, release + 0.05, release + 0.5)["value"]
check("the level falls after release", released[-1] < sounding[-1] / 2, f"{sounding[-1]} to {released[-1]}")

ready = between(machine.written("doc read"), press, machine.now)
registers = {int(address) & 0xe0 for address in ready["address"] if address != CONVERTER}
check("in play the OS reads back only volume and control", registers == {VOLUME, CONTROL},
      sorted(hex(register) for register in registers))

machine, press, release = play([48 + 3 * i for i in range(8)])
doc = machine.written("doc")
control = between(doc[(doc["address"] & 0xe0) == CONTROL], press, release)
running = control[control["value"] & 1 == 0]
channels = {(int(address) & 31, int(value) >> 4 & 7) for address, value in zip(running["address"], running["value"])}
check("voice v has the slots 3v, 3v+1 and 3v+2", channels == {(slot, slot // 3) for slot in range(24)},
      sorted(channels))
full_pass = interval(at(between(doc, press + 0.1, release), PITCH))
check("a pass is longer with eight voices", full_pass > pass_time + 0.5, f"{full_pass:.3f} ms")

machine.controls[MOD_WHEEL] = 255
moved = machine.now
machine.run_until(moved + 0.2)
sent = bytes(between(machine.written("midi out"), moved, machine.now)["value"])
check("the mod wheel is sent as controller 1", sent[:2] == bytes([0xb0, 1]) and sent[-1] == 127, sent.hex(" "))

# MALLET, whose oscillators do not all want the same chip of a pair.
machine, press, release = play([48 + 3 * i for i in range(8)], program=1)
doc = machine.written("doc")
registers = dict(zip(doc["address"].tolist(), doc["value"].tolist()))
chips = [registers[TABLE + slot] >> 7 for slot in range(24)]
ahead = [registers[CONTROL + slot] >> 7 == chips[(slot + 1) % 24] for slot in range(24)]
check("control bit 7 is written a slot ahead", all(ahead) and set(chips) == {0, 1}, f"{sum(ahead)} of 24")

machine = Sq80(library)
machine.boot()
machine.load_program(OWN_PROGRAM)
machine.run_until(machine.now + LOADING_TIME)
loaded = bytes(machine.ram[EDIT_BUFFER:EDIT_BUFFER + PROGRAM_SIZE])
check("a program sent by SysEx arrives in the edit buffer", loaded == OWN_PROGRAM, loaded[:6])


def first_voice(stream):
    """The values written to each register and control voltage of the first voice, from the start of its oscillators."""
    doc = stream["port"] == PORTS.index("doc")
    slots = range(3)
    starts = doc & np.isin(stream["address"], [CONTROL + slot for slot in slots]) & (stream["value"] & 1 == 0)
    sounding = np.arange(len(stream)) >= np.flatnonzero(starts)[0]
    places = [(doc, register + slot) for register in (PITCH, PITCH_HIGH, VOLUME) for slot in slots]
    places += [(~doc, address) for address in (FILTER, RESONANCE, PAN, LEVEL)]
    return [stream["value"][sounding & chip & (stream["address"] == address)] for chip, address in places]


mallet = factory_programs()[1]
machine, press, release = play([60], program=1)
chosen = first_voice(between(machine.log(), press, release))
note = [(0, [0x90, 60, 100])]
sent, own = (first_voice(reference_stream(library, Scenario(program, note, 1.1))) for program in (mallet, OWN_PROGRAM))


def alike(some, others):
    """Whether they agree for as long as both last, since the last pass may be cut short."""
    return all(np.array_equal(*(values[:min(len(one), len(other))] for values in (one, other)))
               for one, other in zip(some, others))


fewest = min(map(len, sent + chosen + own))
check("MALLET plays alike from SysEx and from the OS's bank", fewest > 50 and alike(sent, chosen),
      f"at least {fewest} values each")
check("a program of our own is told apart", not alike(own, chosen), "compared with MALLET")


def stream_hash(stream):
    fields = ("time", "port", "address", "value")
    return hashlib.sha256(b"".join(stream[field].tobytes() for field in fields)).hexdigest()


single_note = [(0.1, [0x90, 60, 100]), (1.1, [0x80, 60, 0])]
chord = [(0.1, [byte for key in (48, 55, 64) for byte in (0x90, key, 100)]),
         *((0.2 + 0.05 * i, [0xb0, 1, 8 * i, 0xe0, 0, 64 + 4 * i]) for i in range(16)),
         (1.2, [byte for key in (48, 55, 64) for byte in (0x80, key, 0)])]
found = {}
for name, messages, expected in (("a note", single_note, NOTE_HASH), ("a chord with wheels", chord, CHORD_HASH)):
    stream = reference_stream(library, Scenario(OWN_PROGRAM, messages, 2))
    found[name] = stream_hash(stream)
    check(f"the reference stream of {name} is unchanged", found[name] == expected,
          f"{len(stream)} writes, {found[name]}")

# A round lasts 96 ms, so that these waits end at different places in one.
streams = [reference_stream(library, Scenario(OWN_PROGRAM, single_note, 2), LOADING_TIME + wait) for wait in (0, 0.13, 0.21)]
writes = [[stream[field].tolist() for field in ("port", "address", "value")] for stream in streams]
fewest = min(map(len, streams))
same = all([field[:fewest] for field in other] == [field[:fewest] for field in writes[0]] for other in writes[1:])
apart = max(np.abs(stream["time"][:fewest].astype(float) - streams[0]["time"][:fewest]).max() for stream in streams)
check("a scenario's writes do not depend on the wait before it", same and fewest > 10000,
      f"{fewest} writes, within {apart / MASTER_CLOCK * 1e3:.3f} ms")

louder = bytearray(OWN_PROGRAM)
louder[OSCILLATOR_1_LEVEL] += 2
changed = stream_hash(reference_stream(library, Scenario(bytes(louder), single_note, 2)))
check("another oscillator level gives another stream", changed != found["a note"], changed)

print(f"{failures} failed")
sys.exit(failures > 0)
