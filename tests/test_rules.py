"""Confirms the rules of the SQ-80's envelopes and LFOs against its OS: the values which oracle/firmware/rules.py
predicts are those which the OS writes in memory, pass by pass, on programs made at random.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy python tests/test_rules.py
"""
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "firmware"))
from firmware import MASTER_CLOCK, PORTS, Scenario, load_library, run_scenario
from rules import SLOWEST_WHOLE_STEP, EnvelopeSettings, Lfo, note, release

VOICES, VOICE_SIZE = 0x4000, 231
TURN = 0x61  # the voice whose turn it is
MEMORY = (TURN, VOICES + 8 * VOICE_SIZE)
# Places in a voice's record: its LFOs are 14 bytes apart, and its envelopes 18.
LFO_PHASE, LFO_SLOW_STEPS, LFO_OUTPUT, LFO_SIZE = 0, 12, 13, 14
ENVELOPE_VALUE, ENVELOPE_SIZE = 0x7a, 18
# The instructions which store an LFO's slow steps as a note starts, its phase and its output in each pass,
# the passes of a new segment of an envelope, and the next voice after a turn.
LFO_START, PHASE_STORE, OUTPUT_STORE, SEGMENT_START, TURN_DONE = 0xf295, 0xf306, 0xf32e, 0xefb1, 0xeacf

VELOCITY_SOURCE, NO_SOURCE = 7, 15
OSCILLATOR = bytes([36, 0, 0xff, 0, 0, 0, 0x80 | 100, 0xff, 0, 0])
FINAL_STAGE = bytes([126, 60, 10, 0xff, 0, 0, 0, 0, 0, 0, 0, 0, 0x8f, 0])
PLAIN_ENVELOPE = bytes([126, 126, 126, 0, 0, 0, 10, 0, 0, 0])
PLAIN_LFO = bytes([20, 0xc0, 0xc0, 0])

failures = 0
library = load_library()
choose = random.Random(80)


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def program(envelopes, lfos):
    return b"".join([b"RANDOM", *envelopes, *lfos, 3 * OSCILLATOR, FINAL_STAGE])


def voice_memory(scenario):
    """The scenario's writes to TURN and to the records of the voices, and the time of its start."""
    machine, start = run_scenario(library, scenario, MEMORY)
    memory = machine.written("memory")
    return memory[(memory["address"] == TURN) | (memory["address"] >= VOICES)], start


def differing(found, expected):
    return next((i for i, pair in enumerate(zip(found, expected)) if pair[0] != pair[1]), min(len(found), len(expected)))


# ---- envelopes ----

def random_envelope(lowest_level):
    levels = [2 * choose.randint(lowest_level, 63) % 256 for _ in range(3)]
    times = [choose.randint(0, 30) for _ in range(3)]
    last = choose.randint(0, 20) | 0x80 * choose.randint(0, 1)
    return bytes([*levels, *times, last, choose.randint(0, 255), choose.randint(0, 63), choose.randint(0, 63)])


def envelope_values(memory, index, passes):
    """The value of an envelope of the first voice at the end of each pass, given where the passes begin."""
    address = VOICES + ENVELOPE_VALUE + index * ENVELOPE_SIZE
    high, low = (np.flatnonzero(memory["address"] == address + i) for i in range(2))
    values = memory["value"][high].astype(np.int8).astype(int) * 256 + memory["value"][low]
    return values[np.searchsorted(low, passes[1:]) - 1].tolist()


HELD, PRESS, DURATION = 5.0, 0.1, 8.0
seen = Counter()
wrong = []
for _ in range(40):
    # The voice ends with its fourth envelope, which therefore stays above 0.
    envelopes = [random_envelope(-63) for _ in range(3)] + [random_envelope(30)]
    key, velocity = choose.randint(24, 100), choose.randint(1, 127)
    memory, start = voice_memory(Scenario(program(envelopes, 3 * [PLAIN_LFO]),
                                          [(PRESS, [0x90, key, velocity]), (PRESS + HELD, [0x80, key, 0])], DURATION))
    began = np.flatnonzero(memory["pc"] == LFO_START)[0]
    passes = np.flatnonzero((memory["pc"] == PHASE_STORE) & (memory["address"] == VOICES + LFO_PHASE))
    passes = passes[passes > began]
    released = (memory["pc"] == SEGMENT_START) & (memory["time"] > start + (PRESS + HELD) * MASTER_CLOCK)
    for index, raw in enumerate(envelopes):
        settings = EnvelopeSettings(raw)
        values = envelope_values(memory, index, passes)
        before = int((passes < np.flatnonzero(released)[index]).sum())
        predicted = [each.value for each in note(settings, key, velocity)]
        ending = [each.value for each in release(settings, predicted[-1])]
        expected = predicted + (before - len(predicted)) * predicted[-1:] + ending
        expected += (len(values) - len(expected)) * [0]
        if values != expected or before <= len(predicted):
            wrong.append((raw.hex(" "), key, velocity, differing(values, expected), len(values), len(expected)))
        peaks = [0] + settings.levels
        seen += Counter(rising=sum(a < b for a, b in zip(peaks, peaks[1:])),
                        falling=sum(a > b for a, b in zip(peaks, peaks[1:])),
                        negative=min(peaks) < 0, steep=settings.steep, linear=not settings.steep,
                        two_part=settings.two_part, one_part=not settings.two_part, values=len(values))
check("the envelopes of 40 random programs have the values predicted", not wrong, wrong[:3] or dict(seen))
check("they are of every kind", len(seen) == 8 and min(seen.values()) >= 5, dict(seen))


# ---- LFOs ----

def random_lfo(wave, fastest):
    source = choose.choice((VELOCITY_SOURCE, NO_SOURCE))
    drifts, resets = choose.randint(0, 1), choose.randint(0, 1)
    return bytes([wave << 6 | choose.randint(0, fastest), (source >> 2) << 6 | choose.randint(0, 63),
                  (source & 3) << 6 | choose.randint(0, 63), resets << 7 | drifts << 6 | choose.randint(0, 40)])


def predicted_lfos(memory, lfos, velocities):
    """The phases and outputs which each LFO of each voice should write, given when its steps and starts came."""
    voices = [[Lfo() for _ in lfos] for _ in range(8)]
    phases, outputs = ({(voice, index): [] for voice in range(8) for index in range(3)} for _ in range(2))
    first_lfo = (memory["address"] - VOICES) % VOICE_SIZE
    events = memory[(memory["pc"] == LFO_START) & (first_lfo == LFO_SLOW_STEPS)
                    | (memory["pc"] == PHASE_STORE) & (first_lfo == LFO_PHASE)
                    | (memory["pc"] == TURN_DONE) & (memory["address"] == TURN)]
    turns = 0
    velocities = iter(velocities)
    sources = [len(lfos) * [0] for _ in voices]
    for event in events:
        if event["pc"] == TURN_DONE:
            for lfo in voices[turns % 8]:
                lfo.take_turn()
            turns += 1
            continue
        voice = (int(event["address"]) - VOICES) // VOICE_SIZE
        if event["pc"] == LFO_START:
            velocity = next(velocities)
            for index, settings in enumerate(lfos):
                voices[voice][index].start(settings)
                source = (settings[1] >> 6) << 2 | settings[2] >> 6
                sources[voice][index] = velocity if source == VELOCITY_SOURCE else 0
            continue
        for index, lfo in enumerate(voices[voice]):
            outputs[voice, index].append(lfo.step(sources[voice][index]))
            phases[voice, index].append(lfo.phase)
    return phases, outputs


seen = Counter()
wrong = []
for _ in range(8):
    lfos = [random_lfo(choose.randint(0, 3), fastest) for fastest in (6, 12, 63)]
    # Twelve notes for eight voices, so that some voices play twice.
    notes = [(0.1 + 0.37 * i, 48 + i, choose.randint(1, 127)) for i in range(12)]
    messages = [message for time, key, velocity in notes
                for message in ((time, [0x90, key, velocity]), (time + 0.3, [0x80, key, 0]))]
    memory, _ = voice_memory(Scenario(program(4 * [PLAIN_ENVELOPE], lfos), messages, 12))
    phases, outputs = predicted_lfos(memory, lfos, [velocity for *_, velocity in notes])
    for quantity, store, place, expected in (("phase", PHASE_STORE, LFO_PHASE, phases),
                                             ("output", OUTPUT_STORE, LFO_OUTPUT, outputs)):
        for (voice, index), values in expected.items():
            address = VOICES + voice * VOICE_SIZE + index * LFO_SIZE + place
            found = memory["value"][(memory["pc"] == store) & (memory["address"] == address)]
            found = found.astype(np.int8).tolist() if quantity == "output" else found.tolist()
            # The scenario may end between the steps of a voice's first LFO and its last.
            if found != values[:len(found)] or len(values) - len(found) > 1:
                wrong.append((quantity, voice, lfos[index].hex(" "), differing(found, values), len(found), len(values)))
            seen[quantity] += len(np.unique(found)) > 1
    starts = memory["pc"] == LFO_START
    seen["voices played twice"] += int((np.unique(memory["address"][starts], return_counts=True)[1] > 1).any())
    for settings in lfos:
        lfo = Lfo()
        lfo.start(settings)
        seen += Counter({f"wave {lfo.wave}": 1, "slow": lfo.frequency < SLOWEST_WHOLE_STEP,
                         "fast": lfo.frequency >= SLOWEST_WHOLE_STEP, "rising": lfo.rising, "falling": not lfo.rising,
                         "drifting": lfo.drifts, "resetting": settings[3] >> 7, "free": not settings[3] >> 7,
                         "velocity": settings[2] >> 6 == 3 and settings[1] >> 6 == 1})
check("the LFOs of 8 random programs have the phases and outputs predicted", not wrong, wrong[:4] or dict(seen))
check("they are of every kind", len(seen) == 15 and min(seen.values()) >= 2, dict(seen))

print(f"{failures} failed")
sys.exit(failures > 0)
