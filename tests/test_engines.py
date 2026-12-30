"""Checks what design/hardware-engine.md says of the SQ8L engine beside the SQ-80's OS.

Needs a C++ compiler, and the OS 1.8 and wave ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy --with scipy python tests/test_engines.py
"""
import sys
from pathlib import Path

import numpy as np

ORACLE = Path(__file__).resolve().parent.parent / "oracle"
sys.path[:0] = [str(ORACLE / "sound"), str(ORACLE / "firmware")]
from compare import FACTORY_BANK, HELD_NOTE, NAMES, NOTE, RATE, RELEASE, falls, load_port, play_port, play_reference
from firmware import load_library, read_rom
from levels import os_cutoffs, os_levels, port_cutoffs, port_levels
from sound import load_renderer, read_wave_rom

PROGRAMS, PROGRAM_SIZE = 0x3000, 102  # in the low ROM
FINAL_LEVEL = 0x58

failures = 0
firmware, port = load_library(), load_port()


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


bank = read_rom("low")[PROGRAMS:PROGRAMS + 40 * PROGRAM_SIZE]
programs = [bank[start:start + PROGRAM_SIZE] for start in range(0, len(bank), PROGRAM_SIZE)]
same = [port.port_is_program(FACTORY_BANK + index, program) for index, program in enumerate(programs)]
check("the OS's 40 programs are SQ8L's", sum(same) == 40, f"{sum(same)} of 40")
swapped = port.port_is_program(FACTORY_BANK, programs[1])
check("another program is told apart", not swapped, swapped)

# The held note, and its release from 0.1 s on.
times = np.array([0.6, 0.8, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8])
for name in ("BELTOM", "MALLET", "SQ-BRS", "FLOON", "HUSH", "CLIOPE"):
    program = NAMES.index(name)
    final = (programs[program][FINAL_LEVEL] & 0x7f) // 2
    expected = os_levels(firmware, program, times) * (final - 12) / final
    furthest = np.abs(port_levels(port, program, times) - expected).max()
    check(f"{name} has the OS's levels, scaled by its final level less 12", expected[0] > 50 and furthest < 6,
          f"within {furthest:.1f} of 255")

# Programs whose envelopes move the filter during the note.
for name in ("BELTOM", "MALLET", "HAUNT", "TOMTWO"):
    program = NAMES.index(name)
    expected = os_cutoffs(firmware, program, times)
    furthest = np.abs(port_cutoffs(port, program, times) - expected).max()
    check(f"{name} has the OS's cutoffs", np.ptp(expected) > 30 and furthest < 4, f"within {furthest} of 255")

# FLOON's oscillators beat, which cancels if its release is measured against the same note held.
renderer, wave_rom, program = load_renderer(), read_wave_rom(), NAMES.index("FLOON")
added = {}
for engine, play in (("the reference", lambda phrase: play_reference(firmware, renderer, wave_rom, program, phrase)),
                     ("SQ8L", lambda phrase: play_port(port, FACTORY_BANK + program, phrase)[0])):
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
