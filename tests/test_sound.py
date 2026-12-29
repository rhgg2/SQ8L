"""Checks the reference sound half against design/hardware-engine.md.

Write streams here are made by hand, with waves of our own, except in the last check. That one needs
the OS and wave ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy python tests/test_sound.py
"""
import math
import sys
from pathlib import Path

import numpy as np

ORACLE = Path(__file__).resolve().parent.parent / "oracle"
sys.path[:0] = [str(ORACLE / "sound"), str(ORACLE / "firmware")]
from firmware import ACCESS, MIDI, PORTS, Sq80, load_library
from sound import SLOT_RATE, load_renderer, read_wave_rom, render

FRAME_RATE = SLOT_RATE / 26
FREQ_LOW, FREQ_HIGH, VOLUME, PAGE, CONTROL, TABLE = 0x00, 0x20, 0x40, 0x80, 0xa0, 0xc0

failures = 0
renderer = load_renderer()


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def stream(settings):
    """A log which writes DOC registers at time 0, after halting every oscillator on its voice's channel."""
    settings = [(CONTROL + i, i // 3 << 4 | 1) for i in range(24)] + settings
    log = np.zeros(len(settings), ACCESS)
    log["port"] = PORTS.index("doc")
    log["address"], log["value"] = zip(*settings)
    return log


def oscillator(index, hz, control=0):
    """Settings for a 256-byte wave at the bottom of the ROM, at full volume."""
    freq = round(hz * (1 << 17) / FRAME_RATE)
    return [(FREQ_LOW + index, freq & 255), (FREQ_HIGH + index, freq >> 8), (VOLUME + index, 255), (PAGE + index, 0),
            (TABLE + index, 0), (CONTROL + index, control)]


def sine_rom(*amplitudes):
    """One amplitude for each 64 KB chip."""
    cycle = np.sin(2 * math.pi * np.arange(65536) / 256)
    return np.concatenate([np.round(128 + amplitude * cycle) for amplitude in amplitudes]).astype(np.uint8)


def hold_level(settings, hz, rom):
    """Amplitude of the hold voltage of voice 0 at one frequency."""
    _, hold = render(renderer, stream(settings), rom, 0, 0.3)
    tail = hold[SLOT_RATE // 10:].astype(float)
    actual = round(hz * (1 << 17) / FRAME_RATE) * FRAME_RATE / (1 << 17)
    window = np.hanning(len(tail))
    return 2 * abs(np.mean(tail * window * np.exp(-2j * math.pi * actual * np.arange(len(tail)) / SLOT_RATE))) / window.mean()


def decibels(ratio):
    return 20 * math.log10(ratio)


plain = sine_rom(100, 100, 100, 100)
trio = {hz: hold_level(sum((oscillator(i, hz) for i in range(3)), []), hz, plain) for hz in (100, 5000, 10000)}
for hz, loss in ((5000, 2.2), (10000, 5.7)):
    measured = -decibels(trio[hz] / trio[100])
    check(f"the hold stage loses {loss} dB at {hz} Hz", abs(measured - loss) < 0.15, f"{measured:.2f} dB")

alone = [hold_level(oscillator(i, 1000), 1000, plain) for i in range(3)]
for i, deficit in ((0, 2.1), (1, 1.1)):
    measured = -decibels(alone[i] / alone[2])
    check(f"oscillator {i + 1} is {deficit} dB below oscillator 3", abs(measured - deficit) < 0.1, f"{measured:.2f} dB")

chips = sine_rom(20, 40, 80, 100)
chosen = {"no bit": (oscillator(1, 1000), 20), "control bit 7 of the slot before": (oscillator(1, 1000) + [(CONTROL, 0x81)], 40),
          "control bit 7 of its own slot": (oscillator(1, 1000, 0x80), 20),
          "table bit 6": (oscillator(1, 1000) + [(TABLE + 1, 0x40)], 80)}
unit = alone[1] / 100
for name, (settings, amplitude) in chosen.items():
    measured = hold_level(settings, 1000, chips) / unit
    check(f"{name} selects the chip of amplitude {amplitude}", abs(measured / amplitude - 1) < 0.05, f"{measured:.1f}")

wrapped = hold_level(oscillator(0, 1000) + [(CONTROL + 23, 0xf1)], 1000, chips) / (alone[0] / 100)
check("the slot before a voice's first can be the last of the frame", abs(wrapped / 40 - 1) < 0.05, f"{wrapped:.1f}")


def output_level(code):
    """RMS of the output for one oscillator, with the filter open and the level DAC at the code."""
    log = stream(oscillator(2, 1000) + [(0xf0, 255), (0xd8, 128), (0xb8, code)])
    log["port"][-3:] = PORTS.index("dac")
    output, _ = render(renderer, log, plain, 0, 0.3)
    return np.sqrt(np.mean(output[SLOT_RATE // 5:].astype(float) ** 2))


full = output_level(255)
for code, expected in ((133, -6.0), (59, -14.2), (35, -20.2)):
    # by hand: a line from nothing at 0.22 V to full at 5 V
    measured = decibels(output_level(code) / full)
    check(f"level {code} is {-expected} dB below full", abs(measured - expected) < 0.1, f"{measured:.2f} dB")
idle = decibels(output_level(9) / full)
check("the OS's lowest level is silent", idle < -60, f"{idle:.1f} dB")

ended = plain.copy()
ended[200] = 0
_, hold = render(renderer, stream(oscillator(0, 100)), ended, 0, 0.1)
check("a zero byte halts its oscillator", np.abs(hold[:5000]).max() > 0.1 and np.abs(hold[20000:]).max() < 1e-6,
      f"{np.abs(hold[:5000]).max():.3f}, then {np.abs(hold[20000:]).max():.1e}")

machine = Sq80(load_library())
machine.boot()
machine.send(MIDI, machine.now, [0xc0, 3])
machine.run_until(machine.now + 0.5)
press = machine.now
machine.send(MIDI, press, [0x90, 69, 100])
machine.run_until(press + 1)
output, _ = render(renderer, machine.log(), read_wave_rom(), press - 0.05, 1.05)
before, after = output[:50_000], output[SLOT_RATE // 2:].sum(axis=1)
spectrum = np.abs(np.fft.rfft(after * np.hanning(len(after))))
strongest = spectrum.argmax() * SLOT_RATE / len(after)
harmonic = strongest / 440
check("the OS plays SQ-BRS in tune through the sound half",
      np.abs(before).max() < 1e-6 and round(harmonic) > 0 and abs(harmonic / round(harmonic) - 1) < 0.01,
      f"strongest partial {strongest:.0f} Hz, {harmonic:.3f} times A4")

print(f"{failures} failed")
sys.exit(failures > 0)
