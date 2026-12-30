"""Confirms the rules by which the SQ-80's OS takes modulation sources to the bytes it writes: every write to the DOC's
frequencies and volumes, and to the DAC, is the one which oracle/firmware/voice.py predicts, in the same order, on
programs made at random.

The prediction runs in lockstep with the OS. Its log tells when each voice was computed and when each event was heard,
while the values come from the program, the notes and the controllers alone.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy python tests/test_voice.py
"""
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "firmware"))
from firmware import PORTS, Scenario, load_library, run_scenario
from voice import Controllers, Voice

DOC, DAC, MEMORY = (PORTS.index(port) for port in ("doc", "dac", "memory"))
VOICES, VOICE_SIZE = 0x4000, 231
TURN = 0x61  # the voice whose turn it is
PART = 0x2d4  # what the OS holds of the controllers
CONTROLLERS = {PART + 6: "bend", PART + 8: "wheel", PART + 9: "pedal", PART + 10: "external", PART + 12: "volume"}
MESSAGES = {"bend": (0xe0, 0), "wheel": (0xb0, 1), "external": (0xb0, 2), "pedal": (0xb0, 4), "volume": (0xb0, 7)}
# Places in a voice's record, which starts 112 bytes before the address in NOTES.md.
LFO_PHASE, LFO_SLOW_STEPS, ENVELOPE_NEXT, VOICE_PRESSURE = 0, 12, 112 + 19, 112 + 99
VOICE_BEND, CUTOFF_STEP = 112 + 92, 112 - 1
# Instructions: the stores of an LFO's slow steps as a note starts and of its phase, the two which begin a release, the
# first and last stores as a voice is computed, and the first writes of its pan, of its second half, of the end of its
# start, and of a step. TURN_DONE stores the next voice after a turn.
LFO_START, PHASE_STORE, RELEASES, BEND_STORE, CUTOFF_STORE = 0xf295, 0xf306, (0xee7a, 0xee87), 0xf413, 0xf099
START_PAN, SETTLE, JUMP, STEP, TURN_DONE = 0xf1a5, 0xf1b1, 0xea32, 0xf1f0, 0xeacf
VOICE_CODE = ((0xea2e, 0xea42), (0xf183, 0xf1dd), (0xf1de, 0xf200))
NO_OUTPUT = 0xf8  # the DAC's address when none of its outputs is selected
BEND_READ = 3000  # master clocks, more than the time from reading the bend to BEND_STORE, even with an interrupt

failures = 0
library = load_library()
choose = random.Random(80)


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def random_bytes(count):
    return bytes(choose.randint(0, 255) for _ in range(count))


def random_envelope(lowest_level):
    levels = [2 * choose.randint(lowest_level, 63) % 256 for _ in range(3)]
    times = [choose.randint(0, 28) for _ in range(3)]
    return bytes([*levels, *times, choose.randint(0, 20) | 0x80 * choose.randint(0, 1), choose.randint(0, 255),
                  choose.randint(0, 63), choose.randint(0, 63)])


def random_oscillator():
    return bytes([choose.randint(0, 96), 8 * choose.randint(0, 31), *random_bytes(3), choose.randint(0, 74),
                  0x80 * (choose.random() < 0.9) | choose.randint(0, 127), *random_bytes(3)])


def random_program():
    envelopes = [random_envelope(-63) for _ in range(3)] + [random_envelope(0)]
    # The flags which keep envelopes going, and the glide, are left out.
    final_stage = bytes([choose.randint(0, 255), choose.randint(0, 255), choose.randint(0, 31), *random_bytes(1),
                         *(choose.randint(0, 127) for _ in range(3)), 0, 0, 0, 0, 0, *random_bytes(1),
                         choose.randint(0, 127)])
    return b"".join([b"RANDOM", *envelopes, random_bytes(12), *(random_oscillator() for _ in range(3)), final_stage])


def controller_message(name, value):
    status, number = MESSAGES[name]
    return [status, number, value]


def random_scenario():
    messages = [(0.05 + 0.01 * i, controller_message(name, choose.randint(0, 127))) for i, name in enumerate(MESSAGES)]
    messages.append((0.12, [0xd0, choose.randint(0, 127)]))
    notes = [(0.2 + 0.31 * i, choose.randint(24, 108), choose.randint(1, 127)) for i in range(8)]
    # Two notes of one key would share their release.
    notes = [entry for i, entry in enumerate(notes) if entry[1] not in [key for _, key, _ in notes[:i]]]
    for start, key, velocity in notes:
        messages += [(start, [0x90, key, velocity]), (start + choose.uniform(0.2, 3), [0x80, key, 0])]
    for _ in range(50):
        name = choose.choice([*MESSAGES, "pressure"])
        value = choose.randint(0, 127)
        message = [0xd0, value] if name == "pressure" else controller_message(name, value)
        messages.append((choose.uniform(0.3, 6), message))
    # A message follows the one before it on the wire.
    return Scenario(random_program(), sorted(messages, key=lambda pair: pair[0]), 7), notes


def lockstep(log, program, notes):
    """The writes found, and those predicted, as rows of voice, address and value, with the last being certain or not.

    A controller which changes while a voice is computed leaves its writes uncertain, until two passes later.
    """
    voices, controllers = [Voice(number) for number in range(8)], Controllers()
    found, expected = [], []
    started, uncertain = set(), Counter()
    computations = turns = 0
    notes = iter(notes)
    memory = log["port"] == MEMORY
    in_voice = memory & (log["address"] >= VOICES) & (log["address"] < VOICES + 8 * VOICE_SIZE)
    # An interrupt's writes to the stack are logged under the instruction before it, so the address is needed too.
    begins, ends = (log["time"][in_voice & (log["pc"] == store)
                                & ((log["address"] - VOICES) % VOICE_SIZE == place)].astype(int)
                    for store, place in ((BEND_STORE, VOICE_BEND), (CUTOFF_STORE, CUTOFF_STEP)))
    changes = log["time"][memory & (np.isin(log["address"], list(CONTROLLERS))
                                    | in_voice & ((log["address"] - VOICES) % VOICE_SIZE == VOICE_PRESSURE))].astype(int)
    ends = np.append(ends, begins[-1:])[:len(begins)]  # the scenario may end within a computation
    disturbed = np.searchsorted(changes, begins - BEND_READ) != np.searchsorted(changes, ends)

    def predict(voice, writes):
        expected.extend((voice, *write, not uncertain[voice]) for write in writes)

    for _, pc, address, port, value, _ in log.tolist():
        if port == MEMORY:
            if address in CONTROLLERS:
                setattr(controllers, CONTROLLERS[address], value)
                continue
            if pc == TURN_DONE and address == TURN:
                if turns % 8 in started:
                    voices[turns % 8].take_turn()
                turns += 1
                continue
            voice, place = divmod(address - VOICES, VOICE_SIZE)
            if not 0 <= voice < 8:
                continue
            if place == VOICE_PRESSURE:
                voices[voice].pressure = value
            elif pc == LFO_START and place == LFO_SLOW_STEPS:
                _, key, velocity = next(notes)
                voices[voice].start(program, key, velocity)
                started.add(voice)
            elif pc in RELEASES and place == ENVELOPE_NEXT:
                voices[voice].release()
            elif pc == PHASE_STORE and place == LFO_PHASE:
                uncertain[voice] = max(uncertain[voice] - 1, 2 * bool(disturbed[computations]))
                computations += 1
                if voice in started:
                    predict(voice, voices[voice].compute(controllers))
            continue
        if port not in (DOC, DAC) or not any(start <= pc <= end for start, end in VOICE_CODE):
            continue
        address &= 0xff
        voice = address % 32 // 3 if port == DOC else address % 8
        if voice not in started or port == DAC and address >= NO_OUTPUT:
            continue
        if pc == START_PAN:
            predict(voice, voices[voice].start_pan())
        elif pc == SETTLE:
            predict(voice, voices[voice].settle())
        elif pc == JUMP:
            predict(voice, voices[voice].jump())
        elif pc == STEP:
            predict(voice, voices[voice].step())
        found.append((voice, address, value))
    return found, expected


KINDS = {0x00: "frequency low", 0x20: "frequency high", 0x40: "volume", 0xb8: "level", 0xd8: "pan", 0xe8: "resonance",
         0xf0: "cutoff"}


def kind(address):
    return KINDS[address & 0xe0 if address < 0x80 else address & 0xf8]


wrong, compared, uncertain_writes, values = [], Counter(), 0, {}
for index in range(int(sys.argv[1]) if len(sys.argv) > 1 else 40):
    scenario, notes = random_scenario()
    machine, _ = run_scenario(library, scenario, (TURN, VOICES + 8 * VOICE_SIZE))
    found, expected = lockstep(machine.log(), scenario.program, notes)
    if abs(len(found) - len(expected)) > 20:
        wrong.append((index, "lengths", len(found), len(expected)))
    for place, (write, prediction) in enumerate(zip(found, expected)):
        if write[:2] != prediction[:2]:
            wrong.append((index, "order", place, write, prediction))
            break
        if not prediction[3]:
            uncertain_writes += 1
            continue
        compared[kind(write[1])] += 1
        values.setdefault(kind(write[1]), set()).add(write[2])
        if write != prediction[:3]:
            wrong.append((index, kind(write[1]), place, write, prediction))
shown = {}
for failure in wrong:
    shown.setdefault(failure[1], failure)
check("the writes of random programs are those predicted, in the same order", not wrong,
      list(shown.values()) + [Counter(failure[1] for failure in wrong)] if wrong else dict(compared))
check("nearly all of them were compared", uncertain_writes < 0.05 * sum(compared.values()), f"{uncertain_writes} were not")
variety = {name: len(seen) for name, seen in values.items()}
check("they are of every kind, with many values", len(variety) == len(KINDS) and min(variety.values()) > 15, variety)

print(f"{failures} failed")
sys.exit(failures > 0)
