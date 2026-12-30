"""Compares the levels and cutoffs of the SQ-80's OS and of the SQ8L engine through one note, on the OS's first
eight programs.

A level is the input of the amplifier's curve, from 0 to 255. The OS sends it through a table to the DAC, and
the table is undone here. A cutoff is the number from 0 to 255 which sets the filter's frequency.

Usage: uv run --no-project --with numpy --with scipy python oracle/sound/levels.py
"""
import numpy as np

from compare import BLOCK, NAMES, NOTE, RATE, factory_program, load_port, play_port
from firmware import MASTER_CLOCK, PORTS, Scenario, factory_programs, load_library, read_rom, reference_stream

TIMES = np.arange(0.85, 1.95, 0.1)
LEVEL_TABLE, VOLUME_TABLE = 0xf91d, 0xf99d
LEVEL_ADDRESSES, CUTOFF_ADDRESSES = 0xb8, 0xf0
VOLUME_REGISTERS = 0x40


def written(firmware, program, times, port, address, velocity=100):
    """The values last written to an address of the DOC or the DAC, at the given seconds from the start of NOTE.

    The program is the 102 bytes of an SQ-80 program.
    """
    [(start, length, [key])] = NOTE
    messages = [(start, [0x90, key, velocity]), (start + length, [0x80, key, 0])]
    stream = reference_stream(firmware, Scenario(program, messages, times[-1] + 0.1))
    writes = stream[(stream["port"] == PORTS.index(port)) & (stream["address"] == address)]
    return writes["value"][np.searchsorted(writes["time"], times * MASTER_CLOCK, side="right") - 1]


def undo_table(table, values):
    """The places, from 0 to 127, of values in a rising table of the ROM. Equal entries give the middle place."""
    offset = table - 0x8000
    entries, first, count = np.unique(np.frombuffer(read_rom("high")[offset:offset + 128], np.uint8),
                                      return_index=True, return_counts=True)
    return np.interp(values, entries, first + (count - 1) / 2)


def os_levels(firmware, program, times):
    """The OS's levels at the given seconds from the start of NOTE, to within 2."""
    return 2 * undo_table(LEVEL_TABLE, written(firmware, program, times, "dac", LEVEL_ADDRESSES))


def os_cutoffs(firmware, program, times, velocity=100):
    """The OS's cutoffs at the given seconds from the start of NOTE."""
    return written(firmware, program, times, "dac", CUTOFF_ADDRESSES, velocity).astype(int)


def os_volumes(firmware, program, times, slot):
    """The OS's volumes, from 0 to 127, of the oscillator in a slot at the given seconds from the start of NOTE."""
    return undo_table(VOLUME_TABLE, written(firmware, program, times, "doc", VOLUME_REGISTERS + slot))


def port_levels(port, program, times):
    """SQ8L's levels at the given seconds from the start of NOTE, on one of its programs of 540 bytes."""
    return play_port(port, program, NOTE).levels[(times * RATE / BLOCK).astype(int)]


def port_cutoffs(port, program, times, velocity=100):
    """SQ8L's cutoffs at the given seconds from the start of NOTE."""
    return play_port(port, program, NOTE, velocity).cutoffs[(times * RATE / BLOCK).astype(int)]


def main():
    firmware, port, programs = load_library(), load_port(), factory_programs()
    for quantity, os_values, port_values in (("level", os_levels, port_levels), ("cutoff", os_cutoffs, port_cutoffs)):
        print(f"{quantity:16}" + "".join(f"{time:6.2f}" for time in TIMES) + "  s")
        for program, name in enumerate(NAMES):
            for engine, values in (("OS", os_values(firmware, programs[program], TIMES)),
                                   ("SQ8L", port_values(port, factory_program(port, program), TIMES))):
                print(f"{name:8}{engine:8}" + "".join(f"{value:6.0f}" for value in values))


if __name__ == "__main__":
    main()
