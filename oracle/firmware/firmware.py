"""Runs the SQ-80's own OS ROM and returns what it writes to the DOC and the CV DAC.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
"""
import ctypes
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import NamedTuple

import numpy as np

HERE = Path(__file__).resolve().parent
ROMS = HERE.parent.parent / "original" / "sq80" / "rom"

MASTER_CLOCK = 8_000_000
MIDI, PANEL = 0, 1
PORTS = ("doc", "doc read", "dac", "midi out", "panel out", "disk", "disk read", "unmapped", "memory")

# The inputs of the DOC's converter, as positions in Sq80.controls.
DATA_SLIDER, PEDAL, PITCH_WHEEL, MOD_WHEEL, BATTERY = range(5)

# What the OS sends the keyboard processor to have it calibrate, and the reply that it is done.
CALIBRATE, CALIBRATED = 0xfd, 0xff

# The OS's ENABLE setting on its MIDI page, whose last choice, KS+CT+PC+SS+SX, admits SysEx.
MIDI_ENABLE, ENABLE_SYSEX = 0xe3, 4
PROGRAM_SIZE = 102

# In memory: the settings of the MASTER and MIDI pages which bear on a performance, the nine parts, and the part of each
# MIDI channel in the modes which have several.
TUNING, BEND_RANGE, BEND_HELD, EXTERNAL_CONTROLLER, MIDI_MODE = 0xd8, 0xdc, 0xdd, 0xe0, 0xe2
OMNI, POLY, MULTI, MONO = range(4)
PARTS, PART_SIZE, PART_COUNT = 0x2d4, 27, 9
CHANNEL_PARTS = 0xbc6
INTERNAL_BANK = 0x1010
FACTORY_PROGRAMS = 0x3000  # in the low ROM
LOADING_TIME = 0.5

# The instruction after which the voice loop begins a round of eight service passes, one for each voice's turn.
ROUND_START = 0xea51

ACCESS = np.dtype([("time", "<u8"), ("pc", "<u2"), ("address", "<u2"), ("port", "u1"), ("value", "u1"),
                   ("padding", "u1", 2)])


class Registers(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint8) for name in ("a", "b", "dp", "cc")]
    _fields_ += [(name, ctypes.c_uint16) for name in ("x", "y", "u", "s", "pc")]


def load_library():
    """Compiles sq80.cpp and loads it."""
    with tempfile.TemporaryDirectory() as scratch:
        built = Path(scratch) / "sq80.so"
        subprocess.run(["c++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-shared", "-fPIC", "-o", built,
                        HERE / "sq80.cpp"], check=True)
        library = ctypes.CDLL(str(built))
    machine, byte, time = ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint64
    signatures = {
        "sq80_new": ([ctypes.c_char_p, ctypes.c_char_p], machine),
        "sq80_free": ([machine], None),
        "sq80_run_until": ([machine, time], ctypes.c_bool),
        "sq80_run_past": ([machine, ctypes.c_uint16, time], ctypes.c_bool),
        "sq80_clock": ([machine], time),
        "sq80_instruction": ([machine], ctypes.c_uint16),
        "sq80_ram": ([machine], ctypes.POINTER(byte)),
        "sq80_controls": ([machine], ctypes.POINTER(byte)),
        "sq80_set_input_pins": ([machine, byte], None),
        "sq80_watch": ([machine, ctypes.c_uint16, ctypes.c_uint16], None),
        "sq80_log_length": ([machine], ctypes.c_size_t),
        "sq80_log": ([machine], machine),
        "sq80_send": ([machine, ctypes.c_int, time, byte], None),
        "cpu6809_step": ([ctypes.POINTER(byte), ctypes.POINTER(Registers)], time),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(library, name)
        function.argtypes = arguments
        function.restype = result
    return library


def read_rom(half):
    with zipfile.ZipFile(ROMS / f"sq80-v1.8-{half}.zip") as archive:
        return archive.read(archive.namelist()[0])


def factory_programs():
    """The 40 programs of the ROM, of 102 bytes each."""
    bank = read_rom("low")[FACTORY_PROGRAMS:FACTORY_PROGRAMS + 40 * PROGRAM_SIZE]
    return [bank[start:start + PROGRAM_SIZE] for start in range(0, len(bank), PROGRAM_SIZE)]


class Settings(NamedTuple):
    """The settings of the instrument, as the OS boots with them."""
    tuning: int = 0  # in 1/256 semitone
    bend_range: int = 2  # semitones
    bend_held: bool = False  # whether only the voices whose keys are down follow the bend
    midi_mode: int = OMNI
    external_controller: int = 2  # its number in MIDI

    def part(self, channel):
        """The part which a MIDI channel plays."""
        return {MULTI: channel, MONO: channel + 1}.get(self.midi_mode, 0)


class Scenario(NamedTuple):
    """A performance: a program of 102 bytes, MIDI messages as pairs of time and bytes, a duration and the settings.

    Times are in seconds from the first start of a round which is at least LOADING_TIME after the program is sent.
    The bank has the other programs which its layers and splits play, by their numbers from 0 to 39.
    """
    program: bytes
    messages: list
    duration: float
    settings: Settings = Settings()
    bank: dict = {}


class Sq80:
    """A running SQ-80 without its sound hardware. Times are in seconds from power-on."""

    def __init__(self, library):
        self.library = library
        self.machine = library.sq80_new(read_rom("low"), read_rom("high"))
        self.ram = np.ctypeslib.as_array(library.sq80_ram(self.machine), (0x2000,))
        self.controls = np.ctypeslib.as_array(library.sq80_controls(self.machine), (8,))

    def __del__(self):
        self.library.sq80_free(self.machine)

    @property
    def now(self):
        return self.library.sq80_clock(self.machine) / MASTER_CLOCK

    def send(self, channel, time, values):
        for value in values:
            self.library.sq80_send(self.machine, channel, round(time * MASTER_CLOCK), value)

    def load_program(self, program):
        """Starts sending the 102 bytes of a program to the OS's edit buffer, as a SysEx dump."""
        if len(program) != PROGRAM_SIZE:
            raise ValueError(f"a program has {PROGRAM_SIZE} bytes, not {len(program)}")
        self.ram[MIDI_ENABLE] = ENABLE_SYSEX
        nybbles = [nybble for byte in program for nybble in (byte & 15, byte >> 4)]
        self.send(MIDI, self.now, [0xf0, 0x0f, 0x02, 0, 1, *nybbles, 0xf7])

    def apply(self, settings):
        """Puts the settings in memory. With several parts, each gets the program of the first."""
        self.set_word(TUNING, settings.tuning)
        self.ram[BEND_RANGE], self.ram[BEND_HELD] = 4 * settings.bend_range, settings.bend_held
        self.ram[MIDI_MODE], self.ram[EXTERNAL_CONTROLLER] = settings.midi_mode, settings.external_controller
        if settings.midi_mode in (MULTI, MONO):
            for i in range(PART_COUNT):
                part = PARTS + i * PART_SIZE
                self.ram[part:part + 3] = self.ram[PARTS:PARTS + 3]
            for channel in range(PART_COUNT - settings.part(0)):
                self.set_word(CHANNEL_PARTS + 2 * channel, PARTS + settings.part(channel) * PART_SIZE)

    def store_program(self, number, program):
        """Puts a program in the internal bank."""
        start = INTERNAL_BANK + number * PROGRAM_SIZE
        self.ram[start:start + PROGRAM_SIZE] = list(program)

    def set_word(self, address, value):
        self.ram[address], self.ram[address + 1] = value >> 8 & 255, value & 255

    def watch(self, start, end):
        """Logs writes to memory from start up to end, from now on, as the port "memory"."""
        self.library.sq80_watch(self.machine, start, end)

    def run_until(self, time):
        if not self.library.sq80_run_until(self.machine, round(time * MASTER_CLOCK)):
            address = self.library.sq80_instruction(self.machine)
            raise RuntimeError(f"undefined opcode at ${address:04X}, {self.now:.6f} s")

    def finish_round(self):
        """Runs until the voice loop begins its next round."""
        if not self.library.sq80_run_past(self.machine, ROUND_START, round((self.now + 1) * MASTER_CLOCK)):
            raise RuntimeError(f"no round began before {self.now:.6f} s")

    def boot(self):
        """Runs from power-on until the OS has shown its programs and is ready for MIDI."""
        self.controls[PITCH_WHEEL] = 128
        self.controls[BATTERY] = 200
        while CALIBRATE not in self.written("panel out")["value"]:
            if self.now > 10:
                raise RuntimeError("the OS did not ask for the keyboard to be calibrated")
            self.run_until(self.now + 0.1)
        self.send(PANEL, self.now, [CALIBRATED])
        self.run_until(self.now + 1)

    def written(self, port):
        log = self.log()
        return log[log["port"] == PORTS.index(port)]

    def log(self):
        """Every access so far, in order, with times in master clocks."""
        length = self.library.sq80_log_length(self.machine)
        if not length:
            return np.empty(0, ACCESS)
        source = self.library.sq80_log(self.machine)
        return np.frombuffer(ctypes.string_at(source, length * ACCESS.itemsize), ACCESS)


def run_scenario(library, scenario, watched=(0, 0), loading_time=LOADING_TIME):
    """Returns the machine at the end of a scenario, with its log, and the scenario's start in master clocks.

    Writes to memory from the first address of watched up to the second are logged from the start.
    """
    machine = Sq80(library)
    machine.boot()
    machine.load_program(scenario.program)
    machine.run_until(machine.now + loading_time)
    machine.finish_round()
    # The settings change the length of a pass, so that before this they would move the start against the OS's timer.
    machine.apply(scenario.settings)
    for number, program in scenario.bank.items():
        machine.store_program(number, program)
    machine.watch(*watched)
    start = library.sq80_clock(machine.machine)
    for time, message in scenario.messages:
        machine.send(MIDI, start / MASTER_CLOCK + time, message)
    machine.run_until(start / MASTER_CLOCK + scenario.duration)
    return machine, start


def reference_stream(library, scenario, loading_time=LOADING_TIME):
    """The writes to the DOC and the DAC in a scenario, with times in master clocks from its start."""
    machine, start = run_scenario(library, scenario, loading_time=loading_time)
    end = start + round(scenario.duration * MASTER_CLOCK)
    log = machine.log()
    written = np.isin(log["port"], [PORTS.index("doc"), PORTS.index("dac")])
    stream = log[written & (log["time"] >= start) & (log["time"] < end)]
    stream["time"] -= start
    return stream
