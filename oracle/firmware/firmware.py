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
LOADING_TIME = 0.5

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


class Scenario(NamedTuple):
    """A performance: a program of 102 bytes, MIDI messages as pairs of time and bytes, and a duration.

    Times are in seconds from LOADING_TIME after the program is sent.
    """
    program: bytes
    messages: list
    duration: float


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

    def watch(self, start, end):
        """Logs writes to memory from start up to end, from now on, as the port "memory"."""
        self.library.sq80_watch(self.machine, start, end)

    def run_until(self, time):
        if not self.library.sq80_run_until(self.machine, round(time * MASTER_CLOCK)):
            address = self.library.sq80_instruction(self.machine)
            raise RuntimeError(f"undefined opcode at ${address:04X}, {self.now:.6f} s")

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


def reference_stream(library, scenario):
    """The writes to the DOC and the DAC in a scenario, with times in master clocks from its start."""
    machine = Sq80(library)
    machine.boot()
    machine.load_program(scenario.program)
    start = round((machine.now + LOADING_TIME) * MASTER_CLOCK)
    end = start + round(scenario.duration * MASTER_CLOCK)
    for time, message in scenario.messages:
        machine.send(MIDI, start / MASTER_CLOCK + time, message)
    machine.run_until(end / MASTER_CLOCK)
    log = machine.log()
    written = np.isin(log["port"], [PORTS.index("doc"), PORTS.index("dac")])
    stream = log[written & (log["time"] >= start) & (log["time"] < end)]
    stream["time"] -= start
    return stream
