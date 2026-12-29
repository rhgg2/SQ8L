"""Disassembles the SQ-80's OS ROM, or finds bytes in it. Addresses and bytes are in hex.

Usage: uv run --no-project --with numpy --with capstone python oracle/firmware/disassemble.py ...
  ADDRESS COUNT [BANK]   COUNT instructions; BANK, from 0, is needed for 7000 to 7FFF
  --find BYTES ...       where each string of bytes occurs, such as an address in an operand
"""
import sys

import capstone

from firmware import read_rom

BANK_SIZE = 0x1000


def disassemble(address, count, bank=0):
    if address >= 0x8000:
        code = read_rom("high")[address - 0x8000:]
    else:
        code = read_rom("low")[bank * BANK_SIZE + address - 0x7000:(bank + 1) * BANK_SIZE]
    decoder = capstone.Cs(capstone.CS_ARCH_M680X, capstone.CS_MODE_M680X_6809)
    position = 0
    for _ in range(count):
        found = next(decoder.disasm(code[position:position + 6], address + position, 1), None)
        size = found.size if found else 1
        text = f"{found.mnemonic} {found.op_str}" if found else "??"
        print(f"{address + position:04x} {code[position:position + size].hex():10} {text}")
        position += size


def find(wanted):
    for half in ("high", "low"):
        rom = read_rom(half)
        offset = rom.find(wanted)
        while offset >= 0:
            place = f"{0x8000 + offset:04x}" if half == "high" else f"bank {offset // BANK_SIZE}, {0x7000 + offset % BANK_SIZE:04x}"
            print(f"{wanted.hex()} at {place}")
            offset = rom.find(wanted, offset + 1)


if __name__ == "__main__":
    if sys.argv[1] == "--find":
        for argument in sys.argv[2:]:
            find(bytes.fromhex(argument))
    else:
        disassemble(int(sys.argv[1], 16), *map(int, sys.argv[2:]))
