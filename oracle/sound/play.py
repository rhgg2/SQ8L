"""Plays the OS's own programs through the reference sound half, to 48 kHz WAV files.

Usage: uv run --no-project --with numpy --with scipy python oracle/sound/play.py [program ...]
Programs count from 0. Files go to oracle/out/.
"""
import sys
import wave
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

from sound import load_renderer, read_wave_rom, render

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "firmware"))
from firmware import MIDI, Sq80, load_library

OUTPUT = HERE.parent / "out"
# start, length and keys
PHRASE = [(0.0, 1.6, [48, 60, 64, 67]), (1.8, 0.35, [72]), (2.2, 0.35, [71]), (2.6, 0.9, [67])]


def perform(firmware, program, phrase=PHRASE):
    """Returns the log of the phrase, and the time at which it begins."""
    machine = Sq80(firmware)
    machine.boot()
    machine.send(MIDI, machine.now, [0xc0, program])
    machine.run_until(machine.now + 0.5)
    begin = machine.now
    for start, length, keys in phrase:
        machine.send(MIDI, begin + start, [byte for key in keys for byte in (0x90, key, 100)])
        machine.send(MIDI, begin + start + length, [byte for key in keys for byte in (0x80, key, 0)])
    machine.run_until(begin + 4.5)
    return machine.log(), begin


def save(path, audio):
    scaled = audio / max(np.abs(audio).max(), 1e-9) * 0.7
    with wave.open(str(path), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(48000)
        file.writeframes((scaled * 32767).astype("<i2").tobytes())


def main():
    firmware, renderer, wave_rom = load_library(), load_renderer(), read_wave_rom()
    OUTPUT.mkdir(exist_ok=True)
    for program in [int(argument) for argument in sys.argv[1:]] or range(8):
        log, begin = perform(firmware, program)
        output, _ = render(renderer, log, wave_rom, begin, 4.4)
        path = OUTPUT / f"program-{program}.wav"
        save(path, resample_poly(output, 6, 125, axis=0))
        print(path)


if __name__ == "__main__":
    main()
