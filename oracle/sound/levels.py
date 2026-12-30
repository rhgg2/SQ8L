"""Compares the levels and cutoffs of the SQ-80's OS and of the SQ8L engine through one note, on the OS's first
eight programs.

A level is the input of the amplifier's curve, from 0 to 255. The OS sends it through a table to the DAC, and
the table is undone here. A cutoff is the number from 0 to 255 which sets the filter's frequency.

Usage: uv run --no-project --with numpy --with scipy python oracle/sound/levels.py
"""
import numpy as np

from compare import BLOCK, FACTORY_BANK, NAMES, NOTE, RATE, load_port, play_port
from firmware import MASTER_CLOCK, PORTS, load_library, read_rom
from play import perform

TIMES = np.arange(0.85, 1.95, 0.1)
LEVEL_TABLE = 0xf91d
LEVEL_ADDRESSES, CUTOFF_ADDRESSES = 0xb8, 0xf0


def dac_codes(firmware, program, times, address):
    """The codes last written to an address of the DAC, at the given seconds from the start of NOTE."""
    log, begin = perform(firmware, program, NOTE)
    written = log[(log["port"] == PORTS.index("dac")) & (log["address"] == address)]
    return written["value"][np.searchsorted(written["time"], (begin + times) * MASTER_CLOCK, side="right") - 1]


def os_levels(firmware, program, times):
    """The OS's levels at the given seconds from the start of NOTE, to within 2."""
    offset = LEVEL_TABLE - 0x8000
    codes, first, count = np.unique(np.frombuffer(read_rom("high")[offset:offset + 128], np.uint8), return_index=True,
                                    return_counts=True)
    return 2 * np.interp(dac_codes(firmware, program, times, LEVEL_ADDRESSES), codes, first + (count - 1) / 2)


def os_cutoffs(firmware, program, times):
    """The OS's cutoffs at the given seconds from the start of NOTE."""
    return dac_codes(firmware, program, times, CUTOFF_ADDRESSES).astype(int)


def port_levels(port, program, times):
    """SQ8L's levels at the given seconds from the start of NOTE."""
    _, levels, _ = play_port(port, FACTORY_BANK + program, NOTE)
    return levels[(times * RATE / BLOCK).astype(int)]


def port_cutoffs(port, program, times):
    """SQ8L's cutoffs at the given seconds from the start of NOTE."""
    _, _, cutoffs = play_port(port, FACTORY_BANK + program, NOTE)
    return cutoffs[(times * RATE / BLOCK).astype(int)]


def main():
    firmware, port = load_library(), load_port()
    for quantity, os_values, port_values in (("level", os_levels, port_levels), ("cutoff", os_cutoffs, port_cutoffs)):
        print(f"{quantity:16}" + "".join(f"{time:6.2f}" for time in TIMES) + "  s")
        for program, name in enumerate(NAMES):
            for engine, values in (("OS", os_values(firmware, program, TIMES)),
                                   ("SQ8L", port_values(port, program, TIMES))):
                print(f"{name:8}{engine:8}" + "".join(f"{value:6.0f}" for value in values))


if __name__ == "__main__":
    main()
