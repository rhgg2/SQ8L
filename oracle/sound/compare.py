"""Compares the reference sound half with the SQ8L engine, on the OS's first eight programs.

Both play the phrase of play.py from the same instant. Prints the level of each octave in the held
chord, and writes WAV files to oracle/out/compare/.

Then both play one note twice, once released and once held. Prints how far the held note falls in the
FALL seconds from the release, and how much further the released note does.

Usage: uv run --no-project --with numpy --with scipy python oracle/sound/compare.py [sound.cpp]
The argument is a variant of sound.cpp to use in its place.
"""
import ctypes
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import numpy as np
from scipy.signal import resample_poly

from play import OUTPUT, PHRASE, perform, save
from sound import HERE, load_renderer, read_wave_rom, render
from firmware import load_library

ROOT = HERE.parent.parent
RATE = 48000
BLOCK = 256
SECONDS = 4.4
NAMES = ("BELTOM", "MALLET", "HAUNT", "SQ-BRS", "TOMTWO", "FLOON", "HUSH", "CLIOPE")
FACTORY_BANK = 384  # where SQ8L keeps the SQ-80's factory programs
PORT_PROGRAM_SIZE = 540
OCTAVES = (125, 250, 500, 1000, 2000, 4000, 8000)
RELEASE = 0.9
NOTE = [(0.0, RELEASE, [67])]
HELD_NOTE = [(0.0, 60.0, [67])]
FALL = 0.8


def load_port():
    """Compiles the SQ8L engine, with its strict floating point, and loads it."""
    engine = ROOT / "src" / "engine"
    sources = [*engine.glob("*.cpp"), *engine.glob("data/*.cpp"), HERE / "port.cpp",
               *(ROOT / "third_party" / "core-math").glob("*.c")]
    with tempfile.TemporaryDirectory() as scratch:
        def build(source):
            compiler = ["cc"] if source.suffix == ".c" else ["c++", "-std=c++17", "-ffp-model=strict"]
            target = Path(scratch) / f"{source.name}.o"
            subprocess.run([*compiler, "-c", "-O2", "-ffp-contract=off", "-w", "-fPIC", f"-I{engine}", "-o", target,
                            source], check=True)
            return target

        with ThreadPoolExecutor() as pool:
            objects = list(pool.map(build, sources))
        built = Path(scratch) / "port.so"
        subprocess.run(["c++", "-shared", "-o", built, *objects], check=True)
        library = ctypes.CDLL(str(built))
    library.port_play.restype = None
    library.port_play.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  *8 * [ctypes.c_void_p]]
    library.port_factory_program.restype = None
    library.port_factory_program.argtypes = [ctypes.c_int, ctypes.c_char_p]
    library.port_convert.restype = None
    library.port_convert.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    return library


def factory_program(library, index):
    """SQ8L's program for one of the SQ-80's factory programs, which count from 0."""
    program = ctypes.create_string_buffer(PORT_PROGRAM_SIZE)
    library.port_factory_program(FACTORY_BANK + index, program)
    return program.raw


def converted_program(library, raw):
    """SQ8L's program for the 102 bytes of an SQ-80 program."""
    program = ctypes.create_string_buffer(PORT_PROGRAM_SIZE)
    library.port_convert(raw, program)
    return program.raw


class Played(NamedTuple):
    """The audio, and the state of the loudest voice at the end of each block."""
    audio: np.ndarray
    levels: np.ndarray
    cutoffs: np.ndarray
    volumes: np.ndarray  # of its three oscillators, from 0 to 127
    lfos: np.ndarray
    frequencies: np.ndarray  # of its three oscillators, as the DOC has them
    pans: np.ndarray  # from -63 to 63


def play_port(library, program, phrase=PHRASE, velocity=100, block=BLOCK, controllers=()):
    """Plays the phrase on one of SQ8L's programs of 540 bytes, after MIDI messages of three bytes for its controllers."""
    events = [(0, *message) for message in controllers]
    events += sorted((round((start + end) * RATE), status, key, strength)
                    for start, length, keys in phrase for key in keys
                    for end, status, strength in ((0, 0x90, velocity), (length, 0x80, 0)))
    rows = np.array(events, np.int32)
    channels = np.zeros((2, round(SECONDS * RATE)), np.float32)
    blocks = -(-channels.shape[1] // block)
    levels, cutoffs, pans = np.empty((3, blocks), np.int32)
    volumes, lfos, frequencies = np.empty((3, blocks, 3), np.int32)
    library.port_play(program, rows.ctypes.data, len(rows), channels.shape[1], block, channels[0].ctypes.data,
                      channels[1].ctypes.data, levels.ctypes.data, cutoffs.ctypes.data, volumes.ctypes.data,
                      lfos.ctypes.data, frequencies.ctypes.data, pans.ctypes.data)
    return Played(channels.T.astype(float), levels, cutoffs, volumes / 256, lfos, frequencies, pans)


def play_reference(firmware, renderer, wave_rom, program, phrase=PHRASE):
    log, begin = perform(firmware, program, phrase)
    output, _ = render(renderer, log, wave_rom, begin, SECONDS)
    return resample_poly(output, 6, 125, axis=0)


def octave_levels(audio):
    """Decibels relative to the total, in the held chord without its first 0.1 s."""
    part = audio[round(0.1 * RATE):round(1.6 * RATE)]
    power = (np.abs(np.fft.rfft(part * np.hanning(len(part))[:, None], axis=0)) ** 2).sum(axis=1)
    hz = np.fft.rfftfreq(len(part), 1 / RATE)
    return np.array([10 * np.log10(power[(hz >= low) & (hz < 2 * low)].sum() / power.sum() + 1e-12) for low in OCTAVES])


def level_near(audio, time):
    """Decibels in the 0.1 s around a time."""
    part = audio[round((time - 0.05) * RATE):round((time + 0.05) * RATE)]
    return 10 * np.log10(np.mean(part ** 2) + 1e-14)


def falls(released, held):
    """Decibels by which NOTE falls in the FALL seconds from its release: held, and further when released.

    The two notes are alike until the release, so that beating between oscillators cancels in the second figure.
    """
    end = RELEASE + FALL
    return level_near(held, RELEASE - 0.05) - level_near(held, end), level_near(held, end) - level_near(released, end)


def main():
    firmware, port, wave_rom = load_library(), load_port(), read_wave_rom()
    renderer = load_renderer(*map(Path, sys.argv[1:]))
    target = OUTPUT / "compare"
    target.mkdir(parents=True, exist_ok=True)
    print(f"{'':8}reference minus SQ8L, dB in the octave from{'':12}held note falls   release adds")
    print(f"{'':8}" + "".join(f"{low:7}" for low in OCTAVES) + "     SQ8L  ref.      SQ8L  ref.")
    joined = []
    for program, name in enumerate(NAMES):
        reference, released, held = (play_reference(firmware, renderer, wave_rom, program, phrase)
                                     for phrase in (PHRASE, NOTE, HELD_NOTE))
        sq8l, sq8l_released, sq8l_held = (play_port(port, factory_program(port, program), phrase).audio
                                          for phrase in (PHRASE, NOTE, HELD_NOTE))
        pairs = zip(falls(sq8l_released, sq8l_held), falls(released, held))
        differences = octave_levels(reference) - octave_levels(sq8l)
        print(f"{name:8}" + "".join(f"{value:7.1f}" for value in differences)
              + "".join(f"{ours:9.1f}{theirs:6.1f} " for ours, theirs in pairs))
        for engine, audio in (("sq8l", sq8l), ("reference", reference)):
            save(target / f"{name}-{engine}.wav", audio)
            joined += [audio / np.sqrt(np.mean(audio ** 2)), np.zeros((RATE // 2, 2))]
    save(target / "all-sq8l-then-reference.wav", np.concatenate(joined))


if __name__ == "__main__":
    main()
