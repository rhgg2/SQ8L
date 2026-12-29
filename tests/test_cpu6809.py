"""Checks the firmware oracle's 6809 against another emulator, and its timing against the data sheet.

Needs a C++ compiler; needs no original files.
Usage: uv run --no-project --with numpy --with MC6809 python tests/test_cpu6809.py
"""
import ctypes
import logging
import random
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "firmware"))
from firmware import Registers, load_library
from MC6809.components.cpu6809 import CPU

logging.disable(logging.CRITICAL)

START = 0x4000
TRIALS = 40
OVERFLOW = 0x02

# Opcodes on which the other emulator departs from the data sheet: SEX leaves A alone when B is
# negative, PSHU and PULU move U in place of S, and it has no software interrupts, SYNC or CWAI.
NOT_COMPARED = {(0x1d,), (0x36,), (0x37,), (0x3f,), (0x10, 0x3f), (0x11, 0x3f), (0x13,), (0x3c,)}
DECIMAL_ADJUST = (0x19,)

# Cycles from the MC6809E data sheet.
CYCLES = {
    "86 00": 2, "96 00": 4, "b6 00 00": 5, "cc 00 00": 3, "dc 00": 5, "fd 00 00": 6, "c3 00 00": 4, "d3 00": 6,
    "8e 00 00": 3, "10 8e 00 00": 4, "10 9e 00": 6, "10 bf 00 00": 7, "10 83 00 00": 5, "10 93 00": 7,
    "0c 00": 6, "7f 00 00": 7, "0d 00": 6, "4c": 2, "0e 00": 3, "7e 00 00": 4, "9d 00": 7, "bd 00 00": 8,
    "20 00": 3, "8d 00": 7, "16 00 00": 5, "17 00 00": 9, "10 21 00 00": 5, "10 27 00 00": 6, "39": 5,
    "34 ff": 17, "35 7f": 15, "34 06": 7, "1f 01": 6, "1e 01": 8, "3a": 3, "3d": 11, "1a 00": 3, "3f": 19, "3b": 15,
    "a6 84": 4, "a6 01": 5, "a6 80": 6, "a6 81": 7, "a6 82": 6, "a6 83": 7, "a6 86": 5, "a6 8b": 8, "a6 88 00": 5,
    "a6 89 00 00": 8, "a6 8c 00": 5, "a6 8d 00 00": 9, "a6 94": 7, "a6 91": 10, "a6 99 00 00": 11,
    "a6 9f 00 00": 9, "30 84": 4, "30 89 00 00": 8, "6e 84": 3, "ad 84": 7, "6c 84": 6, "ed 84": 5,
}


class Memory:
    """Plain memory with the interface the other emulator expects."""

    def __init__(self):
        self.data = bytearray(0x10000)

    def read_byte(self, address):
        return self.data[address & 0xffff]

    def read_word(self, address):
        return self.read_byte(address) << 8 | self.read_byte(address + 1)

    def write_byte(self, address, value):
        self.data[address & 0xffff] = value & 0xff

    def write_word(self, address, value):
        self.write_byte(address, value >> 8)
        self.write_byte(address + 1, value)


library = load_library()
other = CPU(Memory(), types.SimpleNamespace(trace=False))
other_registers = (other.accu_a, other.accu_b, other.direct_page, None, other.index_x, other.index_y,
                   other.user_stack_pointer, other.system_stack_pointer, other.program_counter)
rng = random.Random(6809)
background = rng.randbytes(0x10000)


def step_ours(code, values):
    memory = (ctypes.c_uint8 * 0x10000).from_buffer_copy(background)
    memory[START:START + len(code)] = code
    registers = Registers(*values)
    cycles = library.cpu6809_step(memory, ctypes.byref(registers))
    return cycles, [getattr(registers, name) for name, _ in Registers._fields_], bytes(memory)


def step_other(code, values):
    """Returns None for an opcode or index mode which the other emulator does not define."""
    other.memory.data = bytearray(background)
    other.memory.data[START:START + len(code)] = bytes(code)
    for register, value in zip(other_registers, values):
        if register is not None:
            register.set(value)
    other.set_cc(values[3])
    try:
        other.get_and_call_next_op()
    except (SystemExit, KeyError, RuntimeError):
        return None
    result = [other.get_cc_value() if register is None else register.value for register in other_registers]
    return result, bytes(other.memory.data)


def random_registers():
    small = [rng.choice([rng.randrange(256), 0, 0x7f, 0x80, 0xff]) for _ in range(4)]
    return small + [rng.randrange(0x10000) for _ in range(4)] + [START]


failures = 0
compared = 0
for opcode in [(o,) for o in range(256) if o not in (0x10, 0x11)] + [(p, o) for p in (0x10, 0x11) for o in range(256)]:
    if opcode in NOT_COMPARED:
        continue
    defined = set()
    compared_before = compared
    for _ in range(TRIALS):
        code = [*opcode, *rng.randbytes(4)]
        values = random_registers()
        cycles, registers, memory = step_ours(code, values)
        expected = step_other(code, values)
        if cycles:
            defined.add("ours")
        if expected is not None:
            defined.add("the other")
        if not cycles or expected is None:
            continue
        if opcode == DECIMAL_ADJUST:  # which leaves overflow undefined
            registers[3] |= OVERFLOW
            expected[0][3] |= OVERFLOW
        compared += 1
        if (registers, memory) != expected:
            failures += 1
            print(f"FAIL {bytes(code).hex(' ')} from {values}: {registers}, expected {expected[0]}")
    if defined and compared == compared_before:
        failures += 1
        print(f"FAIL {bytes(opcode).hex(' ')}: defined only by {' and '.join(sorted(defined))}")

for text, expected in CYCLES.items():
    # Condition codes with E and Z set, so that RTI pulls everything and LBEQ branches.
    background = bytes([0x84]) * 0x10000
    cycles, _, _ = step_ours(bytes.fromhex(text), [0, 0, 0, 0x84, 0x1000, 0x2000, 0x3000, 0x5000, START])
    if cycles != expected:
        failures += 1
        print(f"FAIL {text}: {cycles} cycles, expected {expected}")

print(f"{compared} instructions compared, {len(CYCLES)} timed, {failures} failed")
sys.exit(failures > 0 or compared < 10000)
