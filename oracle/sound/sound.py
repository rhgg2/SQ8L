"""Renders a write stream through the reference sound half, at one sample per DOC slot.

Needs a C++ compiler. The wave ROM archives go in original/sq80/rom/.
"""
import ctypes
import subprocess
import tempfile
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROMS = HERE.parent.parent / "original" / "sq80" / "rom"

SLOT_RATE = 1_000_000


def load_renderer(source=HERE / "sound.cpp"):
    """Compiles sound.cpp, or a variant of it, and loads it."""
    with tempfile.TemporaryDirectory() as scratch:
        built = Path(scratch) / "sound.so"
        subprocess.run(["c++", "-std=c++17", "-O3", "-ffast-math", "-Wall", "-Wextra", "-shared", "-fPIC", "-o", built,
                        source], check=True)
        library = ctypes.CDLL(str(built))
    size, real, pointer = ctypes.c_uint64, ctypes.c_double, ctypes.c_void_p
    library.render.restype = None
    library.render.argtypes = [pointer, size, pointer, size, size, real, real, real, pointer, pointer]
    return library


def read_wave_rom():
    chips = []
    for i in range(1, 5):
        with zipfile.ZipFile(ROMS / f"sq80-waverom-{i}.zip") as archive:
            chips.append(archive.read(archive.namelist()[0]))
    return np.frombuffer(b"".join(chips), np.uint8)


def render(library, log, wave_rom, start, seconds, drive=0.5, feedback_limit=0.05, oscillation_volts=2.8):
    """Stereo output and the hold voltage of voice 0. The log is firmware.py's, from power-on."""
    first, slots = round(start * SLOT_RATE), round(seconds * SLOT_RATE)
    output, hold = np.empty((slots, 2), np.float32), np.empty(slots, np.float32)
    log, wave_rom = np.ascontiguousarray(log), np.ascontiguousarray(wave_rom)
    library.render(log.ctypes.data, len(log), wave_rom.ctypes.data, first, slots, drive, feedback_limit,
                   oscillation_volts, output.ctypes.data, hold.ctypes.data)
    return output, hold
