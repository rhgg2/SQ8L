"""Confirms the rules by which the SQ-80's OS takes modulation sources to the bytes it writes: every write to the DOC's
frequencies and volumes, and to the DAC, is the one which oracle/firmware/voice.py predicts, in the same order, on
programs made at random.

The prediction runs in lockstep with the OS. Its log tells when each voice was computed and when each event was heard,
while the values come from the program, the settings, the notes and the controllers alone. In half of the scenarios
nine MIDI channels have a part each, and in the others they share one.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy python tests/test_voice.py
"""
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "firmware"))
from firmware import PART_COUNT, PART_SIZE, PARTS, PORTS, Scenario, Settings, load_library, run_scenario
from voice import Part, Voice

DOC, DAC, MEMORY = (PORTS.index(port) for port in ("doc", "dac", "memory"))
VOICES, VOICE_SIZE = 0x4000, 231
TURN = 0x61  # the voice whose turn it is
PLACES = {6: "bend", 8: "wheel", 9: "pedal", 10: "external", 11: "pressure", 12: "volume"}  # in the record of a part
CONTROLLERS = {PARTS + i * PART_SIZE + place: (i, name) for i in range(PART_COUNT) for place, name in PLACES.items()}
NOTE_OFF, NOTE_ON, KEY_PRESSURE, CONTROLLER, CHANNEL_PRESSURE = 0x80, 0x90, 0xa0, 0xb0, 0xd0
MESSAGES = {"bend": (0xe0, 0), "wheel": (CONTROLLER, 1), "external": (CONTROLLER, 2), "pedal": (CONTROLLER, 4),
            "volume": (CONTROLLER, 7), "pressure": (CHANNEL_PRESSURE,)}
SUSTAIN = 64
# Places in a voice's record, which starts 112 bytes before the address in NOTES.md.
LFO_PHASE, LFO_SLOW_STEPS, ENVELOPE_NEXT, VOICE_PRESSURE = 0, 12, 112 + 19, 112 + 99
CUTOFF_STEP, KEY_STATE, KEY_DOWN = 112 - 1, 112 + 9, 2
BENT_PITCH = 0x8d  # the bend and tuning of the voice being computed, with its key
# Instructions: the stores of an LFO's slow steps as a note starts and of its phase, the two which begin a release, the
# first and last stores as a voice is computed, and the first writes of its pan, of its second half, of the end of its
# start, and of a step. TURN_DONE stores the next voice after a turn, PRESSURE_STORE the pressure of a message, and
# PRESSURE_CLEAR that of a voice which is freed.
LFO_START, PHASE_STORE, RELEASES, BENT_STORE, CUTOFF_STORE = 0xf295, 0xf306, (0xee7a, 0xee87), 0xf47c, 0xf099
START_PAN, SETTLE, JUMP, STEP, TURN_DONE = 0xf1a5, 0xf1b1, 0xea32, 0xf1f0, 0xeacf
PRESSURE_STORE, PRESSURE_CLEAR = 0x7c82, 0x7b2b
VOICE_CODE = ((0xea2e, 0xea42), (0xf183, 0xf1dd), (0xf1de, 0xf200))
NO_OUTPUT = 0xf8  # the DAC's address when none of its outputs is selected
BEND_READ = 3000  # master clocks, more than the time from reading the bend to BENT_STORE, even with an interrupt

failures = 0
library = load_library()
choose = random.Random(80)


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def random_bytes(count):
    return bytes(choose.randint(0, 255) for _ in range(count))


def random_envelope(lowest_level):
    levels = [2 * choose.randint(lowest_level, 63) % 256 for _ in range(3)]
    times = [choose.randint(0, 28) for _ in range(3)]
    return bytes([*levels, *times, choose.randint(0, 20) | 0x80 * choose.randint(0, 1), choose.randint(0, 255),
                  choose.randint(0, 63), choose.randint(0, 63)])


def random_oscillator():
    return bytes([choose.randint(0, 96), 8 * choose.randint(0, 31), *random_bytes(3), choose.randint(0, 74),
                  0x80 * (choose.random() < 0.9) | choose.randint(0, 127), *random_bytes(3)])


def random_program():
    envelopes = [random_envelope(-63) for _ in range(3)] + [random_envelope(0)]
    # The flags which keep envelopes going, and the glide, are left out.
    final_stage = bytes([choose.randint(0, 255), choose.randint(0, 255), choose.randint(0, 31), *random_bytes(1),
                         *(choose.randint(0, 127) for _ in range(3)), 0, 0, 0, 0, 0, *random_bytes(1),
                         choose.randint(0, 127)])
    return b"".join([b"RANDOM", *envelopes, random_bytes(12), *(random_oscillator() for _ in range(3)), final_stage])


def controller_message(name, channel):
    status, *number = MESSAGES[name]
    return [status | channel, *number, choose.randint(0, 127)]


def random_scenario(multi):
    """A scenario, and its notes as (start, channel, key, velocity)."""
    messages = [(0.01, controller_message(name, channel)) for channel in range(PART_COUNT) for name in MESSAGES]
    notes, places = [], set()
    for i in range(8):
        channel, key = choose.randrange(PART_COUNT), choose.randint(24, 108)
        if notes and choose.random() < 0.3:
            key = notes[-1][2]  # which another channel may play too
        # Two notes of one key and part would share their release.
        if (channel * multi, key) not in places:
            places.add((channel * multi, key))
            notes.append((0.2 + 0.31 * i, channel, key, choose.randint(1, 127)))
    for start, channel, key, velocity in notes:
        lifted = start + choose.uniform(0.2, 3)
        messages += [(start, [NOTE_ON | channel, key, velocity]), (lifted, [NOTE_OFF | channel, key, 0])]
        if choose.random() < 0.5:
            messages += [(lifted - 0.1, [CONTROLLER | channel, SUSTAIN, 127]),
                         (lifted + choose.uniform(0.2, 2), [CONTROLLER | channel, SUSTAIN, 0])]
        messages.append((start + choose.uniform(0.1, 3), [KEY_PRESSURE | channel, key, choose.randint(0, 127)]))
    for _ in range(80):
        channel = choose.choice(notes)[1]
        messages.append((choose.uniform(0.3, 6), controller_message(choose.choice([*MESSAGES]), channel)))
    settings = Settings(8 * choose.randint(-32, 31), choose.randint(0, 12), choose.random() < 0.5, multi)
    # A message follows the one before it on the wire.
    return Scenario(random_program(), sorted(messages, key=lambda pair: pair[0]), 7, settings), notes


def expected_pressures(messages, multi):
    """What each voice is sent by the messages of pressure, in order, as pairs of voice and value."""
    places, sent = [], []  # the part and key of each voice
    for _, (status, *data) in messages:
        kind, part = status & 0xf0, (status & 15) * multi
        if kind == NOTE_ON:
            places.append((part, data[0]))
        elif kind == CHANNEL_PRESSURE:
            sent += [(voice, data[0]) for voice, place in enumerate(places) if place[0] == part]
        elif kind == KEY_PRESSURE:
            sent += [(voice, data[1]) for voice, place in enumerate(places) if place == (part, data[0])]
    return sent


def lockstep(log, program, settings, notes):
    """The writes found, and those predicted, as rows of voice, address and value, with the last being certain or not.
    Then the pressures sent to voices, whether the note of each voice freed had ended, and how many passes had a voice
    whose bend was not that of its part.

    A controller which changes while a voice is computed leaves its writes uncertain for four passes: the change can reach
    the depth of the third LFO, that of the second a pass later and that of the first a pass after that, and the steps of
    the next pass start from the cutoff which results.
    """
    voices, parts = [Voice(number) for number in range(8)], [Part() for _ in range(PART_COUNT)]
    found, expected, pressures, freed, kept_bends = [], [], [], [], 0
    started, uncertain = set(), Counter()
    computations = turns = 0
    notes = iter(notes)
    memory = log["port"] == MEMORY
    in_voice = memory & (log["address"] >= VOICES) & (log["address"] < VOICES + 8 * VOICE_SIZE)
    # An interrupt's writes to the stack are logged under the instruction before it, so the address is needed too.
    begins = log["time"][memory & (log["pc"] == BENT_STORE) & (log["address"] == BENT_PITCH)].astype(int)
    ends = log["time"][in_voice & (log["pc"] == CUTOFF_STORE)
                       & ((log["address"] - VOICES) % VOICE_SIZE == CUTOFF_STEP)].astype(int)
    changes = log["time"][memory & (np.isin(log["address"], list(CONTROLLERS))
                                    | in_voice & ((log["address"] - VOICES) % VOICE_SIZE == VOICE_PRESSURE))].astype(int)
    ends = np.append(ends, begins[-1:])[:len(begins)]  # the scenario may end within a computation
    disturbed = np.searchsorted(changes, begins - BEND_READ) != np.searchsorted(changes, ends)

    def predict(voice, writes):
        expected.extend((voice, *write, not uncertain[voice]) for write in writes)

    for _, pc, address, port, value, _ in log.tolist():
        if port == MEMORY:
            if address in CONTROLLERS:
                part, name = CONTROLLERS[address]
                setattr(parts[part], name, value)
                continue
            if pc == TURN_DONE and address == TURN:
                if turns % 8 in started:
                    voices[turns % 8].take_turn()
                turns += 1
                continue
            voice, place = divmod(address - VOICES, VOICE_SIZE)
            if not 0 <= voice < 8:
                continue
            if pc == PRESSURE_STORE and place == VOICE_PRESSURE:
                voices[voice].pressure = value
                pressures.append((voice, value))
            elif pc == PRESSURE_CLEAR and place == VOICE_PRESSURE:
                freed.append(voices[voice].ended)
                voices[voice].finish()
            elif place == KEY_STATE and voice in started and not value & KEY_DOWN:
                voices[voice].lift_key()
            elif pc == LFO_START and place == LFO_SLOW_STEPS:
                _, channel, key, velocity = next(notes)
                voices[voice].start(program, parts[channel * settings.multi], key, velocity)
                started.add(voice)
            elif pc in RELEASES and place == ENVELOPE_NEXT:
                voices[voice].release()
            elif pc == PHASE_STORE and place == LFO_PHASE:
                uncertain[voice] = max(uncertain[voice] - 1, 4 * bool(disturbed[computations]))
                computations += 1
                if voice in started:
                    predict(voice, voices[voice].compute(settings))
                    kept_bends += voices[voice].bend != voices[voice].part.bend - 64
            continue
        if port not in (DOC, DAC) or not any(start <= pc <= end for start, end in VOICE_CODE):
            continue
        address &= 0xff
        voice = address % 32 // 3 if port == DOC else address % 8
        if voice not in started or port == DAC and address >= NO_OUTPUT:
            continue
        if pc == START_PAN:
            predict(voice, voices[voice].start_pan())
        elif pc == SETTLE:
            predict(voice, voices[voice].settle())
        elif pc == JUMP:
            predict(voice, voices[voice].jump())
        elif pc == STEP:
            predict(voice, voices[voice].step())
        found.append((voice, address, value))
    return found, expected, pressures, freed, kept_bends


KINDS = {0x00: "frequency low", 0x20: "frequency high", 0x40: "volume", 0xb8: "level", 0xd8: "pan", 0xe8: "resonance",
         0xf0: "cutoff"}


def kind(address):
    return KINDS[address & 0xe0 if address < 0x80 else address & 0xf8]


wrong, compared, uncertain_writes, values = [], Counter(), 0, {}
wrong_pressures, pressure_count, all_freed, kept_bends = [], 0, [], Counter()
for index in range(int(sys.argv[1]) if len(sys.argv) > 1 else 40):
    scenario, notes = random_scenario(multi=index % 2 == 1)
    machine, _ = run_scenario(library, scenario, (TURN, VOICES + 8 * VOICE_SIZE))
    settings = scenario.settings
    found, expected, pressures, freed, kept = lockstep(machine.log(), scenario.program, settings, notes)
    kept_bends[settings.bend_held] += kept
    pressure_count += len(pressures)
    all_freed += freed
    if pressures != expected_pressures(scenario.messages, settings.multi):
        wrong_pressures.append(index)
    if abs(len(found) - len(expected)) > 20:
        wrong.append((index, "lengths", len(found), len(expected)))
    for place, (write, prediction) in enumerate(zip(found, expected)):
        if write[:2] != prediction[:2]:
            wrong.append((index, "order", place, write, prediction))
            break
        if not prediction[3]:
            uncertain_writes += 1
            continue
        compared[kind(write[1])] += 1
        values.setdefault(kind(write[1]), set()).add(write[2])
        if write != prediction[:3]:
            wrong.append((index, kind(write[1]), place, write, prediction))
shown = {}
for failure in wrong:
    shown.setdefault(failure[1], failure)
check("the writes of random programs are those predicted, in the same order", not wrong,
      list(shown.values()) + [Counter(failure[1] for failure in wrong)] if wrong else dict(compared))
check("nine tenths of them were compared", uncertain_writes < 0.1 * sum(compared.values()), f"{uncertain_writes} were not")
variety = {name: len(seen) for name, seen in values.items()}
check("they are of every kind, with many values", len(variety) == len(KINDS) and min(variety.values()) > 15, variety)

check("a message of pressure reaches the voices of its part, or those of its key", not wrong_pressures and pressure_count > 100,
      f"{pressure_count} reached voices, wrong in {wrong_pressures}")
check("a voice is freed only when its note has ended", len(all_freed) > 100 and all(all_freed), f"{len(all_freed)} freed")
check("some voices kept their bend while that of their part moved", kept_bends[True] > 100 and not kept_bends[False],
      dict(kept_bends))

print(f"{failures} failed")
sys.exit(failures > 0)
