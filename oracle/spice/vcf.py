"""Measurements on the CEM3379 filter netlist.

Usage: vcf.py    prints distortion against level, and oscillation against resonance voltage
"""
import math

import numpy as np

from ngspice import simulate

STAGES = {"tanh": "stage_tanh.lib", "transistor": "stage_transistor.lib"}
SUPPLIES = "vcc vcc 0 12\nvee vee 0 -5\n"
CUTOFF = 200e-6 / (2 * math.pi * 33e-9)  # Hz, at a frequency control voltage of 0
STEPS_PER_CYCLE = 400


def _run(stage, source, analysis, cv=0, vq=0):
    circuit = SUPPLIES + source + f"\nx1 in out vcc vee vcf cv={cv} vq={vq}\n"
    return simulate(circuit, analysis, ["v(out)"], [STAGES[stage], "vcf.lib"])


def stage_current(stage, voltages, tail=10e-6):
    """Current out of one stage held at 0 V, as a share of its tail current."""
    step = voltages[1] - voltages[0]
    circuit = SUPPLIES + f"vin in 0 0\nvhold out 0 0\nx1 in out vcc vee stage tail={tail}\n.param thermal=0.025865"
    _, current = simulate(circuit, f"dc vin {voltages[0]} {voltages[-1] + step / 2} {step}", ["i(vhold)"],
                          [STAGES[stage]])
    return current / tail


def small_signal_response(stage, cv=0, vq=0):
    """Frequencies from 1 Hz to 100 kHz, and the gain at each for a vanishing input."""
    circuit = SUPPLIES + f"vin in 0 dc 0 ac 1\nx1 in out vcc vee vcf cv={cv} vq={vq}\n"
    return simulate(circuit, "ac dec 100 1 100k", ["mag(v(out))"], [STAGES[stage], "vcf.lib"])


def distortion(stage, peak, ratio):
    """Harmonics 2 to 10 over the fundamental, for a sine at `ratio` times the cutoff."""
    freq = CUTOFF * ratio
    settle = max(10, math.ceil(12 * ratio))
    step = 1 / (freq * STEPS_PER_CYCLE)
    time, out = _run(stage, f"vin in 0 sin(0 {peak} {freq})",
                     f"tran {step} {(settle + 2) / freq} {settle / freq} {step}")
    even = np.linspace(settle / freq, (settle + 2) / freq, 4096, endpoint=False)
    spectrum = np.abs(np.fft.rfft(np.interp(even, time, out)))
    harmonics = spectrum[4:22:2]
    return math.sqrt(np.sum(harmonics ** 2)) / spectrum[2]


def oscillation(stage, vq, cycles=150):
    """Peak-to-peak voltage and frequency at the end of a run with no input, after a kick."""
    step = 1 / (CUTOFF * 200)
    time, out = _run(stage, "vin in 0 pwl(0 0 1u 20m 200u 20m 201u 0)", f"tran {step} {cycles / CUTOFF} 0 {step}", vq=vq)
    late = time > 0.8 * time[-1]
    time, out = time[late], out[late]
    centred = out - (out.max() + out.min()) / 2
    rising = np.flatnonzero((centred[:-1] < 0) & (centred[1:] >= 0))
    freq = (len(rising) - 1) / (time[rising[-1]] - time[rising[0]]) if len(rising) > 1 else 0.0
    return out.max() - out.min(), freq


def main():
    ratios = [1 / 16, 1 / 8, 1 / 4, 1 / 2, 1]
    print("distortion %, no resonance; columns are input frequency over cutoff")
    print("stage       peak mV" + "".join(f"{ratio:9.4f}" for ratio in ratios))
    for stage in STAGES:
        for peak in (0.045, 0.07, 0.09, 0.18):
            print(f"{stage:10} {peak * 1e3:8.0f}"
                  + "".join(f"{100 * distortion(stage, peak, ratio):9.3f}" for ratio in ratios))
    print("\noscillation; the first stage's volts peak to peak, and frequency over cutoff")
    for stage in STAGES:
        for vq in (2.43, 2.7, 2.9, 3.1, 3.5, 4.0, 5.0):
            swing, freq = oscillation(stage, vq)
            print(f"{stage:10} {vq:5.2f} V {swing * 1e3:9.2f} mV {freq / CUTOFF:7.3f}")


if __name__ == "__main__":
    main()
