"""Disassembles the SQ-80's OS ROM, or finds bytes or the uses of an address in it. Addresses and bytes are in hex.

Usage: uv run --no-project --with numpy --with capstone python oracle/firmware/disassemble.py ...
  ADDRESS COUNT [BANK]   COUNT instructions; BANK, from 0, is needed for 7000 to 7FFF
  --find BYTES ...       where each string of bytes occurs, such as an address in an operand
  --uses OPERAND ...     the instructions which use each address, or each field of a record such as 99,y, whose offset
                         is in decimal as it is in the disassembly; a few may be data that looks like code
"""
import re
import sys

import capstone

from firmware import read_rom

BANK_SIZE = 0x1000
LEAD_IN = 24  # bytes before an instruction from which decoding is tried


def new_decoder():
    return capstone.Cs(capstone.CS_ARCH_M680X, capstone.CS_MODE_M680X_6809)


def disassemble(address, count, bank=0):
    if address >= 0x8000:
        code = read_rom("high")[address - 0x8000:]
    else:
        code = read_rom("low")[bank * BANK_SIZE + address - 0x7000:(bank + 1) * BANK_SIZE]
    decoder = new_decoder()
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


def operand_used(instruction):
    """The address an instruction uses, or its field as in 99,y, or None. An immediate counts if it has 16 bits."""
    text = instruction.op_str.strip("[]<>").replace(" ", "")
    if re.fullmatch(r"-?\d+,[xyus]", text):
        return text
    if re.fullmatch(r"\$[0-9a-f]+", text):
        return int(text[1:], 16)
    opcode_size = 2 if instruction.bytes[0] in (0x10, 0x11) else 1
    if re.fullmatch(r"#-?\d+", text) and instruction.size - opcode_size == 2:
        return int(text[1:]) & 0xffff
    return None


def likely_instructions(code, address):
    """The instructions on which decoding from most of the bytes just before them arrives."""
    decoder = new_decoder()
    decoded = [next(decoder.disasm(code[i:i + 6], address + i, 1), None) for i in range(len(code))]
    for i, instruction in enumerate(decoded):
        starts = range(max(i - LEAD_IN, 0), i)
        arrivals = 0
        for place in starts:
            while place < i:
                place += decoded[place].size if decoded[place] else 1
            arrivals += place == i
        if instruction and 2 * arrivals >= len(starts):
            yield instruction


def find_uses(wanted):
    low = read_rom("low")
    regions = [("", 0x8000, read_rom("high"))]
    regions += [(f"bank {i}, ", 0x7000, low[i * BANK_SIZE:(i + 1) * BANK_SIZE]) for i in range(len(low) // BANK_SIZE)]
    for region, address, code in regions:
        for instruction in likely_instructions(code, address):
            if operand_used(instruction) in wanted:
                print(f"{region}{instruction.address:04x} {instruction.mnemonic} {instruction.op_str}")


if __name__ == "__main__":
    if sys.argv[1] == "--find":
        for argument in sys.argv[2:]:
            find(bytes.fromhex(argument))
    elif sys.argv[1] == "--uses":
        find_uses({operand if "," in operand else int(operand, 16) for operand in sys.argv[2:]})
    else:
        disassemble(int(sys.argv[1], 16), *map(int, sys.argv[2:]))
