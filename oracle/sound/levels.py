"""Compares the levels of the SQ-80's OS and of the SQ8L engine through one note, on the OS's first eight programs.

A level is the input of the amplifier's curve, from 0 to 255. The OS sends it through a table to the DAC, and
the table is undone here.

Usage: uv run --no-project --with numpy --with scipy python oracle/sound/levels.py
"""
import numpy as np

from compare import BLOCK, FACTORY_BANK, NAMES, RATE, load_port, play_port
from firmware import MASTER_CLOCK, PORTS, load_library, read_rom
from play import perform

NOTE = [(0.0, 0.9, [67])]
TIMES = np.arange(0.85, 1.95, 0.1)
LEVEL_TABLE = 0xf91d
LEVEL_ADDRESSES = 0xb8


def os_levels(firmware, program, times):
    """The OS's levels at the given seconds from the start of NOTE, to within 2."""
    log, begin = perform(firmware, program, NOTE)
    written = log[(log["port"] == PORTS.index("dac")) & (log["address"] == LEVEL_ADDRESSES)]
    latest = np.searchsorted(written["time"], (begin + times) * MASTER_CLOCK, side="right") - 1
    offset = LEVEL_TABLE - 0x8000
    codes, first, count = np.unique(np.frombuffer(read_rom("high")[offset:offset + 128], np.uint8), return_index=True,
                                    return_counts=True)
    return 2 * np.interp(written["value"][latest], codes, first + (count - 1) / 2)


def port_levels(port, program, times):
    """SQ8L's levels at the given seconds from the start of NOTE."""
    _, levels = play_port(port, FACTORY_BANK + program, NOTE)
    return levels[(times * RATE / BLOCK).astype(int)]


def main():
    firmware, port = load_library(), load_port()
    print(f"{'':16}" + "".join(f"{time:6.2f}" for time in TIMES) + "  s")
    for program, name in enumerate(NAMES):
        for engine, levels in (("OS", os_levels(firmware, program, TIMES)), ("SQ8L", port_levels(port, program, TIMES))):
            print(f"{name:8}{engine:8}" + "".join(f"{level:6.0f}" for level in levels))


if __name__ == "__main__":
    main()
