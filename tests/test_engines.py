"""Checks what design/hardware-engine.md says of the SQ8L engine beside the SQ-80's OS.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy --with scipy python tests/test_engines.py
"""
import sys
from pathlib import Path

import numpy as np

ORACLE = Path(__file__).resolve().parent.parent / "oracle"
sys.path[:0] = [str(ORACLE / "sound"), str(ORACLE / "firmware")]
from compare import FACTORY_BANK, NAMES, load_port
from firmware import load_library, read_rom
from levels import os_levels, port_levels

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

print(f"{failures} failed")
sys.exit(failures > 0)
