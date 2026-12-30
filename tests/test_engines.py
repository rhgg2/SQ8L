"""Checks what design/hardware-engine.md says of the SQ8L engine beside the SQ-80's OS.

Needs a C++ compiler, and the OS 1.8 and wave ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy --with scipy python tests/test_engines.py
"""
import random
import sys
from pathlib import Path

import numpy as np

ORACLE = Path(__file__).resolve().parent.parent / "oracle"
sys.path[:0] = [str(ORACLE / "sound"), str(ORACLE / "firmware")]
from compare import (BLOCK, HELD_NOTE, NAMES, NOTE, RATE, RELEASE, converted_program, factory_program, falls, load_port,
                     play_port, play_reference)
from firmware import factory_programs, load_library
from levels import os_cutoffs, os_levels, os_volumes, port_cutoffs, port_levels
from rules import LINEAR_VELOCITY, Lfo, byte
from sound import load_renderer, read_wave_rom
from voice import EXTERNAL, KEY, KEY_SCALED, OFF, PEDAL, PRESSURE, STEEP, VOLUME_TABLE, WHEEL, Controllers, Voice

FINAL_LEVEL = 0x58
ENVELOPE_2_VELOCITY = 0x17
SQ8L_CONTROL_RATE = 83.592575

failures = 0
firmware, port = load_library(), load_port()


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


programs = factory_programs()
same = [converted_program(port, program) == factory_program(port, index) for index, program in enumerate(programs)]
check("the OS's 40 programs are SQ8L's", sum(same) == 40, f"{sum(same)} of 40")
swapped = converted_program(port, programs[1]) == factory_program(port, 0)
check("another program is told apart", not swapped, swapped)

# The held note, and its release from 0.1 s on.
times = np.array([0.6, 0.8, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8])
for name in ("BELTOM", "MALLET", "SQ-BRS", "FLOON", "HUSH", "CLIOPE"):
    program = NAMES.index(name)
    final = (programs[program][FINAL_LEVEL] & 0x7f) // 2
    expected = os_levels(firmware, programs[program], times) * (final - 12) / final
    furthest = np.abs(port_levels(port, factory_program(port, program), times) - expected).max()
    check(f"{name} has the OS's levels, scaled by its final level less 12", expected[0] > 50 and furthest < 6,
          f"within {furthest:.1f} of 255")

# Programs whose envelopes move the filter during the note.
for name in ("BELTOM", "MALLET", "HAUNT", "TOMTWO"):
    program = NAMES.index(name)
    expected = os_cutoffs(firmware, programs[program], times)
    furthest = np.abs(port_cutoffs(port, factory_program(port, program), times) - expected).max()
    check(f"{name} has the OS's cutoffs", np.ptp(expected) > 30 and furthest < 4, f"within {furthest} of 255")

# Velocity moves the filter of SQ-BRS, and none of its envelopes. SQ8L puts it through the linear table first.
program, gaps, taken = NAMES.index("SQ-BRS"), [], []
for velocity in (64, 80, 100, 112, 127):
    difference = (os_cutoffs(firmware, programs[program], times, velocity)
                  - port_cutoffs(port, factory_program(port, program), times, velocity))
    gaps.append(set(difference.tolist()))
    taken.append({velocity - byte(LINEAR_VELOCITY + velocity)})
check("SQ-BRS's cutoff is lower in SQ8L by what the table takes from velocity", gaps == taken and {7} in taken, gaps)

# MALLET's third oscillator, in the first slot, follows its second envelope, which has the steep velocity table.
times = np.arange(0.4, 0.9, 0.05)
mallet = programs[NAMES.index("MALLET")]
linear = bytearray(mallet)
linear[ENVELOPE_2_VELOCITY] &= 0xfe
volumes = play_port(port, converted_program(port, mallet), NOTE).volumes[(times * RATE / BLOCK).astype(int), 2]
steep_gap, linear_gap = (np.abs(os_volumes(firmware, bytes(program), times, 0) - volumes) for program in (mallet, linear))
check("MALLET's third oscillator is quieter in the OS", steep_gap.min() > 10, f"by {steep_gap.round(1)} of 127")
# What remains is mostly the step of the envelope, which SQ8L finds by exact division and the OS from a table.
check("with the linear table in the OS most of the difference goes", linear_gap.max() < steep_gap.min() / 2,
      f"within {linear_gap.max():.1f} of 127")


# ---- LFOs ----

BLOCK_IN_TICK = 16  # samples, much shorter than SQ8L's pass of 574
NOTHING = 0xc0  # with the same bits in the next byte, no modulation of the depth
ENVELOPE, OSCILLATOR = bytes([126, 126, 126, 0, 0, 0, 10, 0, 0, 0]), bytes([36, 0, 0xff, 0, 0, 0, 0x80 | 100, 0xff, 0, 0])
FINAL_STAGE = bytes([126, 60, 10, 0xff, 0, 0, 0, 0, 0, 0, 0, 0, 0x8f, 0])


def port_lfos(lfos):
    """The outputs of the LFOs in SQ8L through a held note, every BLOCK_IN_TICK samples."""
    program = b"".join([b"LFOS  ", 4 * ENVELOPE, *lfos, 3 * OSCILLATOR, FINAL_STAGE])
    return play_port(port, converted_program(port, program), HELD_NOTE, block=BLOCK_IN_TICK).lfos


passes = 340
middles = ((np.arange(passes) + 0.5) / SQ8L_CONTROL_RATE * RATE / BLOCK_IN_TICK).astype(int)
for waves in ((0, 1, 2), (3, 0, 1)):
    lfos = [bytes([wave << 6 | 20 + 9 * i, NOTHING | 50, NOTHING | 50, 0x80]) for i, wave in enumerate(waves)]
    outputs = port_lfos(lfos)[middles]
    for i, settings in enumerate(lfos):
        lfo = Lfo()
        lfo.start(settings)
        predicted = np.array([lfo.step() for _ in range(passes - 1)])
        apart = outputs[1:, i] - predicted
        check(f"wave {waves[i]} is the OS's in SQ8L, a pass later and rounded up where negative",
              np.ptp(predicted) > 40 and set(apart.tolist()) <= {0, 1} and not apart[predicted >= 0].any(),
              f"{np.count_nonzero(apart)} of {len(apart)} are 1 higher")

slow_square = bytes([0x80 | 1, NOTHING, NOTHING | 63, 0x80 | 5])
steps = np.flatnonzero(np.diff(port_lfos(3 * [slow_square])[:, 0]))
interval = np.diff(steps).mean() * BLOCK_IN_TICK / RATE * SQ8L_CONTROL_RATE
check("SQ8L steps its delay every 8 1/8 passes", len(steps) > 20 and abs(interval - 8.125) < 0.03,
      f"{len(steps)} steps, {interval:.3f} passes apart")


# ---- modulation ----

choose = random.Random(80)
SETTLED = 0.2  # seconds into a note
WHEEL_MESSAGE, EXTERNAL_MESSAGE = (0xb0, 1), (0xb0, 2)


def static_program(sources):
    """A random program whose only modulations are by the sources given. It avoids the extremes of pitch."""
    def two_sources():
        return choose.choice(sources) | choose.choice(sources) << 4

    def oscillator():
        pitch_amounts = [2 * choose.randint(-32, 31) & 255 for _ in range(2)]
        volume_amounts = [2 * choose.randint(-63, 63) & 255 for _ in range(2)]
        return bytes([choose.randint(36, 71), 8 * choose.randint(0, 31), two_sources(), *pitch_amounts, choose.randint(0, 53),
                      0x80 | 2 * choose.randint(0, 63), two_sources(), *volume_amounts])

    # Negative amounts for the filter and pan have a check of their own.
    final = bytes([126, choose.randint(0, 127), 10, two_sources(), choose.randint(0, 63), choose.randint(0, 63),
                   2 * choose.randint(0, 63), 0, 0, 0, 0, 0, choose.randint(1, 14) << 4 | choose.choice(sources),
                   choose.randint(0, 63)])
    return b"".join([b"STATIC", 4 * ENVELOPE, 3 * bytes([20, NOTHING, NOTHING, 0]), *(oscillator() for _ in range(3)), final])


def port_voice(program, key, messages):
    """SQ8L's frequencies, DOC volumes, cutoff and pan for a held note."""
    played = play_port(port, converted_program(port, program), [(0.0, 60.0, [key])], controllers=messages)
    block = round(SETTLED * RATE / BLOCK)
    volumes = [byte(VOLUME_TABLE + int(np.clip(volume, 0, 127))) for volume in played.volumes[block]]
    return played.frequencies[block].tolist(), volumes, played.cutoffs[block], played.pans[block]


def os_voice(program, key, controllers, pressure=0):
    """The same by the OS's rules, with its pan on SQ8L's scale."""
    voice = Voice(0)
    voice.pressure = pressure
    voice.start(program, key, 100)
    writes = [value for _, value in voice.compute(controllers)]
    return ([low | high << 8 for low, high in zip(writes[::3], writes[1::3])], voice.volumes, voice.cutoff_goal,
            (voice.pan_goal >> 1) - 64)


same, apart, moved = 0, {"cutoff": set(), "pan": set()}, set()
for _ in range(100):
    program = static_program((STEEP, KEY, KEY_SCALED, WHEEL, EXTERNAL))
    key, wheel, external = choose.randint(36, 96), choose.randint(0, 127), choose.randint(0, 127)
    ours = os_voice(program, key, Controllers(wheel=wheel, external=external))
    theirs = port_voice(program, key, [(*WHEEL_MESSAGE, wheel), (*EXTERNAL_MESSAGE, external)])
    same += ours[:2] == theirs[:2]
    apart["cutoff"].add(int(theirs[2] - ours[2]))
    apart["pan"].add(int(theirs[3] - ours[3]))
    moved.add(ours[2])
check("static modulations give SQ8L the OS's pitches and volumes", same == 100, f"{same} of 100")
check("and its cutoffs and pans, to within 1", all(gaps <= {0, 1} for gaps in apart.values()) and len(moved) > 30, apart)

# A program whose cutoff follows one source.
for source, name, heard, unheard in (
        (PEDAL, "the pedal is controller 4 in the OS and 36", (0xb0, 36, 100), (0xb0, 4, 100)),
        (PRESSURE, "the pressure of the channel is lost", (0xa0, 60, 100), (0xd0, 100, 0))):
    program = bytearray(static_program((OFF,)))
    program[89], program[91:95] = 20, (OFF << 4 | source, 40, 0, 0)
    expected = os_voice(program, 60, Controllers(pedal=100), pressure=100)[2]
    rest = os_voice(program, 60, Controllers())[2]
    found = [int(port_voice(bytes(program), 60, [message])[2]) for message in (heard, unheard)]
    check(f"{name} in SQ8L", found == [expected, rest] and expected > rest + 20, found)

# The amounts for the filter and pan have 7 bits with a sign, which SQ8L drops as it converts its factory bank.
FILTER_AMOUNTS, PAN_AMOUNT = ((92, 0x10c), (93, 0x10f)), (101, 0x139)
lost = {index for index, program in enumerate(programs) for ours, theirs in (*FILTER_AMOUNTS, PAN_AMOUNT)
        if program[ours] & 0x40 and factory_program(port, index)[theirs] == program[ours] & 0x7f}
check("negative amounts for the filter or pan are positive in SQ8L's copy of 8 factory programs", len(lost) == 8,
      [programs[index][:6].decode() for index in sorted(lost)])

# FLOON's oscillators beat, which cancels if its release is measured against the same note held.
renderer, wave_rom, program = load_renderer(), read_wave_rom(), NAMES.index("FLOON")
added = {}
for engine, play in (("the reference", lambda phrase: play_reference(firmware, renderer, wave_rom, program, phrase)),
                     ("SQ8L", lambda phrase: play_port(port, factory_program(port, program), phrase).audio)):
    released, held = play(NOTE), play(HELD_NOTE)
    before = round(RELEASE * RATE) - 100  # clear of the reach of the resampling filter
    furthest = np.abs(released - held)[:before].max() / np.abs(held).max()
    check(f"a held note in {engine} is the released one until the release", furthest < 1e-6, f"within {furthest:.1g}")
    added[engine] = falls(released, held)[1]
check("FLOON's release is the same in both engines",
      added["SQ8L"] > 20 and abs(added["the reference"] - added["SQ8L"]) < 4,
      ", ".join(f"{fall:.1f} dB in {engine}" for engine, fall in added.items()))

print(f"{failures} failed")
sys.exit(failures > 0)
