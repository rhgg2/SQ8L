"""Tells the time by the SQ-80's own code: a walker goes along the instructions of the OS ROM, and adds up their cycles.

The walker sees no data. Its caller says which way each branch goes, and what is done at an instruction.
"""
import ctypes
from collections import deque
from typing import NamedTuple

from firmware import Registers, read_rom

CYCLE = 4  # master clocks
BYTE_TIME = 2560  # of a byte on the MIDI wire, in master clocks
TIMER_PERIOD = 8000
INTERRUPT_ENTRY = 19 * CYCLE
INTERRUPT_RETURN = 15 * CYCLE  # with every register, as an interrupt of this kind saves them
INTERRUPT_HANDLER = 0x853d

# The low ROM is banked. The code for notes is in bank 2, and the loop of the display's task in bank 0.
BANK_SIZE = 0x1000
NOTE_BANK, DISPLAY_BANK, DISPLAY_LOOP = 2, 0, slice(0x711e, 0x712e)

CONDITIONS = range(0x22, 0x30)  # the opcodes of conditional branches, long ones after LONG
LONG = 0x10
EACH_FLAG = (0, 1, 2, 4, 8)  # each condition holds for one of these and fails for another
CALLS, INDEXED_CALL, INDEXED_JUMP = (0xbd, 0x9d, 0x8d, 0x17), 0xad, 0x6e
JUMPS = (0x7e, 0x0e, 0x16, 0x20)
RETURN, RETURN_FROM_INTERRUPT = 0x39, 0x3b
PUSH, PULL, FLAGS, PROGRAM_COUNTER = 0x34, 0x35, 1, 0x80
MASK, UNMASK, INTERRUPT_FLAG = 0x1a, 0x1c, 0x10

(STRAIGHT, BRANCH, CALL, CALL_BY_POINTER, JUMP, JUMP_BY_POINTER, LEAVE, LEAVE_INTERRUPT, SAVE_MASK, RESTORE_MASK, SET_MASK,
 CLEAR_MASK) = range(12)


class Instruction(NamedTuple):
    kind: int
    length: int  # in master clocks
    next: int  # the instruction after it, or the one to which it goes if that is fixed
    target: int | None = None  # of a branch which is taken
    taken_length: int = 0
    leaves: bool = False  # whether an instruction which restores the mask also returns


class Block(NamedTuple):
    """Instructions up to the first at which something can happen, with where each begins."""
    addresses: list
    starts: list  # master clocks from the start of the block
    last: Instruction
    length: int


class Code:
    """The instructions of the ROM, with the cycles which our 6809 takes over each."""

    def __init__(self, library):
        self.library = library
        self.memory = (ctypes.c_uint8 * 0x10000)()
        low, high = read_rom("low"), read_rom("high")
        image = bytearray(0x7000) + low[NOTE_BANK * BANK_SIZE:(NOTE_BANK + 1) * BANK_SIZE] + high
        offset = DISPLAY_BANK * BANK_SIZE - 0x7000
        image[DISPLAY_LOOP] = low[DISPLAY_LOOP.start + offset:DISPLAY_LOOP.stop + offset]
        self.image = bytes(image)
        self.instructions = {}

    def word(self, address):
        return self.image[address] << 8 | self.image[address + 1]

    def execute(self, address, flags):
        """Returns the length of an instruction and the address of the next, on registers which mean nothing."""
        ctypes.memmove(self.memory, self.image, len(self.image))
        registers = Registers(cc=flags, x=0x1000, y=0x1000, u=0x1000, s=0x1f00, pc=address)
        cycles = self.library.cpu6809_step(self.memory, registers)
        if not cycles:
            raise LookupError(f"undefined opcode at ${address:04X}")
        return cycles * CYCLE, registers.pc

    def at(self, address):
        if address not in self.instructions:
            self.instructions[address] = self._decode(address)
        return self.instructions[address]

    def _decode(self, address):
        opcode, operand = self.image[address], self.image[address + 1]
        if opcode in CONDITIONS or opcode == LONG and operand in CONDITIONS:
            after = address + (4 if opcode == LONG else 2)
            lengths = {next_address: length for length, next_address in (self.execute(address, flags) for flags in EACH_FLAG)}
            target = next(place for place in lengths if place != after)
            return Instruction(BRANCH, lengths[after], after, target, lengths[target])
        length, after = self.execute(address, 0)
        if opcode == RETURN_FROM_INTERRUPT:
            return Instruction(LEAVE_INTERRUPT, INTERRUPT_RETURN, 0)
        if opcode in (INDEXED_CALL, INDEXED_JUMP):
            size = 4 if operand == 0x9f else 3 if operand & 0x8f in (0x88, 0x8c) else 2
            return Instruction(CALL_BY_POINTER if opcode == INDEXED_CALL else JUMP_BY_POINTER, length, address + size)
        if opcode in CALLS:
            return Instruction(CALL, length, address + (2 if opcode in (0x9d, 0x8d) else 3), after)
        if opcode in (PUSH, PULL) and operand & FLAGS:
            return Instruction(SAVE_MASK if opcode == PUSH else RESTORE_MASK, length, address + 2,
                               leaves=opcode == PULL and bool(operand & PROGRAM_COUNTER))
        if opcode == RETURN or opcode == PULL and operand & PROGRAM_COUNTER:
            return Instruction(LEAVE, length, 0)
        kind = STRAIGHT
        if opcode in JUMPS:
            kind = JUMP
        elif opcode == MASK and operand & INTERRUPT_FLAG:
            kind = SET_MASK
        elif opcode == UNMASK and not operand & INTERRUPT_FLAG:
            kind = CLEAR_MASK
        return Instruction(kind, length, after)

    def branch_from(self, address):
        """The first instruction from an address on whose way out is a question."""
        while self.at(address).kind not in (BRANCH, CALL_BY_POINTER, JUMP_BY_POINTER):
            instruction, opcode = self.at(address), self.image[address]
            if instruction.kind == JUMP:
                address += 2 if opcode in (0x0e, 0x20) else 3
            elif instruction.kind in (LEAVE, LEAVE_INTERRUPT):
                address += 2 if opcode == PULL else 1
            else:
                address = instruction.next
        return address


class Walker:
    """Goes along the code from an address, with interrupts from a timer and from the bytes which arrive.

    The keys of ways are addresses in the code. The first branch from there on goes as the function says, which returns
    whether a conditional branch is taken, or the address to which a pointer leads. The functions which actions lists for
    an address are called as its instruction ends. The instructions in writes each write the next byte of outbox, and
    those in on_grid address the DOC, whose grid has a point grid_offset before the start.
    """

    def __init__(self, code, start, timer_start, arrivals, ways, actions, writes, on_grid, grid_offset):
        self.code, self.address, self.clock = code, start, 0
        self.timer, self.arrivals = timer_start, deque(arrivals)
        self.ways = {code.branch_from(address): way for address, way in ways.items()}
        self.actions, self.writes, self.on_grid = actions, writes, on_grid
        self.grid_offset = grid_offset
        self.stops = {*actions, *writes, *on_grid}
        self.blocks = {}
        self.stack, self.masks, self.masked = [], [], False
        self.outbox, self.stream = deque(), []
        self.set_alarm()

    def set_alarm(self):
        """Follows a change to the timer or to the bytes which wait."""
        self.alarm = min(self.timer, self.arrivals[0][0]) if self.arrivals else self.timer

    def acknowledge_timer(self):
        while self.timer <= self.clock:
            self.timer += TIMER_PERIOD
        self.set_alarm()

    def take_byte(self):
        value = self.arrivals.popleft()[1]
        self.set_alarm()
        return value

    def block_at(self, address):
        addresses, starts, length = [], [], 0
        while True:
            instruction = self.code.at(address)
            addresses.append(address)
            starts.append(length)
            length += instruction.length
            if instruction.kind != STRAIGHT or address in self.stops:
                return Block(addresses, starts, instruction, length)
            address = instruction.next

    def run(self, end):
        while self.clock < end:
            block = self.blocks.get(self.address)
            if block is None:
                block = self.blocks[self.address] = self.block_at(self.address)
            if not self.masked and self.alarm <= self.clock + block.starts[-1]:
                # The interrupt waits for the end of an instruction.
                place = next(i for i, start in enumerate(block.starts) if self.clock + start >= self.alarm)
                self.clock += block.starts[place] + INTERRUPT_ENTRY
                self.stack.append(block.addresses[place])
                self.masks.append(self.masked)
                self.address, self.masked = INTERRUPT_HANDLER, True
                continue
            self.clock += block.length
            self.finish(block.addresses[-1], block.last)

    def finish(self, address, instruction):
        if address in self.on_grid:
            self.clock += (self.clock + self.grid_offset) % (2 * CYCLE)
        if address in self.writes:
            if not self.outbox:
                raise LookupError(f"nothing to write at ${address:04X}, {self.clock}")
            self.stream.append((self.clock, *self.outbox.popleft()))
        if address in self.actions:
            for action in self.actions[address]:
                action()
        kind, self.address = instruction.kind, instruction.next
        if kind == BRANCH:
            if self.which_way(address):
                self.address = instruction.target
                self.clock += instruction.taken_length - instruction.length
        elif kind == CALL:
            self.stack.append(instruction.next)
            self.address = instruction.target
        elif kind == CALL_BY_POINTER:
            self.stack.append(instruction.next)
            self.address = self.which_way(address)
        elif kind == JUMP_BY_POINTER:
            self.address = self.which_way(address)
        elif kind == LEAVE:
            self.address = self.stack.pop()
        elif kind == LEAVE_INTERRUPT:
            self.address, self.masked = self.stack.pop(), self.masks.pop()
        elif kind == SAVE_MASK:
            self.masks.append(self.masked)
        elif kind == RESTORE_MASK:
            self.masked = self.masks.pop()
            if instruction.leaves:
                self.address = self.stack.pop()
        elif kind in (SET_MASK, CLEAR_MASK):
            self.masked = kind == SET_MASK

    def which_way(self, address):
        if address not in self.ways:
            raise LookupError(f"no way is known out of ${address:04X}")
        return self.ways[address]()
