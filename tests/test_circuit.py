"""Checks the CEM3379 filter netlist against the voice circuit of design/hardware-engine.md.

Needs ngspice on PATH; needs no original files. Usage: python tests/test_circuit.py
"""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "spice"))
from vcf import STAGES, oscillation, small_signal_response, stage_current

failures = 0


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def decibels(ratio):
    return 20 * math.log10(ratio)


def four_pole_gain(ratio):
    """Three poles at the cutoff and one at 70/75 of it, by hand."""
    last = (33e-9 / 470e-12) / 75
    return 1 / (math.hypot(1, ratio) ** 3 * math.hypot(1, ratio / last))


def cutoff_of(freqs, gains):
    """The frequency at which the gain has fallen as far as the formula's does at cutoff."""
    return np.exp(np.interp(-four_pole_gain(1) * gains[0], -gains, np.log(freqs)))


for stage in STAGES:
    voltages = np.linspace(-0.15, 0.15, 13)
    current = stage_current(stage, voltages)
    fitted = np.tanh(voltages / (2 * 0.025865))
    correlation = np.corrcoef(current, fitted)[0, 1]
    check(f"{stage}: current is a tanh of the input", correlation > 0.99, f"correlation {correlation:.4f}")

    freqs, gains = small_signal_response(stage)
    cutoff = cutoff_of(freqs, gains)
    check(f"{stage}: cutoff at 0 mV is within the data sheet's spread", 650 < cutoff < 1650, f"{cutoff:.0f} Hz")
    for ratio in (0.5, 2, 8):
        error = decibels(np.interp(cutoff * ratio, freqs, gains) / four_pole_gain(ratio))
        check(f"{stage}: four poles, at {ratio} of cutoff", abs(error) < 0.3, f"{error:+.2f} dB from the formula")

    rise = cutoff_of(*small_signal_response(stage, cv=28.5e-3)) / cutoff
    check(f"{stage}: cutoff rises by e for 28.5 mV", abs(rise / math.e - 1) < 0.02, f"by {rise:.3f}")

    drop = decibels(small_signal_response(stage, vq=2.8)[1][0] / gains[0])
    check(f"{stage}: passband drops 6 dB at oscillation", abs(drop + 6) < 0.5, f"{drop:+.2f} dB")

    quiet, _ = oscillation(stage, 2.43)
    loud, _ = oscillation(stage, 3.1)
    check(f"{stage}: silent at the OS's highest resonance", quiet < 1e-4, f"{quiet * 1e3:.4f} mV")
    check(f"{stage}: oscillates past 2.8 V", loud > 1e-3, f"{loud * 1e3:.1f} mV")

print(f"{failures} failed")
sys.exit(failures > 0)
