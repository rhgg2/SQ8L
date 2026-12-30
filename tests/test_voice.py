"""Confirms the rules by which the SQ-80's OS gives notes to voices, and takes modulation sources to the bytes it writes:
every write to the DOC and the DAC in play is the one which oracle/firmware/notes.py and voice.py predict, in the same
order, on programs made at random.

The prediction runs in lockstep with the OS. Its log tells when each voice was computed and when each event was heard,
while the choice of voices and the values come from the programs, the settings, the notes and the controllers alone.
Half of the scenarios are calm: eight notes, each with a voice to itself, and many controllers. The others are busy: many
notes on few keys, with every flag of a program, layers, splits and the three ways to share parts among channels.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy python tests/test_voice.py
"""
import random
import sys
from collections import Counter, deque
from pathlib import Path
from typing import NamedTuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "firmware"))
from firmware import (MASTER_CLOCK, MONO, MULTI, OMNI, PART_COUNT, PART_SIZE, PARTS, PORTS, Scenario, Settings, load_library,
                      run_scenario)
from notes import Allocator, Lift, Move
from voice import CONTROL, SIZE, SLOTS, TABLE, Part, Voice, new_doc

DOC, DAC, MEMORY = (PORTS.index(port) for port in ("doc", "dac", "memory"))
VOICES, VOICE_SIZE = 0x4000, 231
EVENT_KEY, EVENT_LAYER, TURN = 0x55, 0x60, 0x61  # two bytes of the event being heard, and the voice whose turn it is
PLACES = {6: "bend", 8: "wheel", 9: "pedal", 10: "external", 11: "pressure", 12: "volume"}  # in the record of a part
CONTROLLERS = {PARTS + i * PART_SIZE + place: (i, name) for i in range(PART_COUNT) for place, name in PLACES.items()}
SUSTAINS = {PARTS + i * PART_SIZE + 7: i for i in range(PART_COUNT)}
NOTE_OFF, NOTE_ON, KEY_PRESSURE, CONTROLLER, CHANNEL_PRESSURE = 0x80, 0x90, 0xa0, 0xb0, 0xd0
MESSAGES = {"bend": (0xe0, 0), "wheel": (CONTROLLER, 1), "external": (CONTROLLER, 2), "pedal": (CONTROLLER, 4),
            "volume": (CONTROLLER, 7), "pressure": (CHANNEL_PRESSURE,)}
SUSTAIN = 64
# Places in a voice's record, which starts 112 bytes before the address in NOTES.md.
LFO_PHASE, VOICE_PRESSURE, VOICE_STEEP, CUTOFF_STEP, KEY_STATE = 0, 112 + 99, 112 + 102, 112 - 1, 112 + 9
BENT_PITCH = 0x8d  # the bend and tuning of the voice being computed, with its key
# Instructions: those which begin to hear a key pressed and lifted, the store of a velocity as a note starts or moves,
# that of an LFO's phase, the first and last stores as a voice is computed, and the first writes of its pan, of its
# oscillators as a note starts, of its second half, of the end of its start, and of a step. TURN_DONE stores the next
# voice after a turn, PEDAL_LIFTED the state of a voice which the pedal releases, PRESSURE_STORE the pressure of a
# message, and PRESSURE_CLEAR that of a voice which is freed.
KEY_PRESSED, KEY_LIFTED, NOTE_BEGUN, PHASE_STORE, CUTOFF_STORE = 0x7a79, 0x7ae8, 0xf3a6, 0xf306, 0xf099
BENT_STORES = (0xf47c, 0xf44c, 0xf474)  # with no glide, and gliding up and down
START_PAN, RUN_OSCILLATORS, SETTLE, JUMP, STEP, TURN_DONE = 0xf1a5, 0xea12, 0xf1b1, 0xea32, 0xf1f0, 0xeacf
PEDAL_LIFTED, PRESSURE_STORE, PRESSURE_CLEAR = 0x7b81, 0x7c82, 0x7b2b
PEDAL_READ = {0x7f3c: False, 0x7f47: True}  # the stores of a voice's state after its key goes up, and the pedal then
MILLISECOND = MASTER_CLOCK // 1000
VOICE_CODE = ((0xea2e, 0xea42), (0xf183, 0xf1dd), (0xf1de, 0xf200))
# The code which writes the DOC's other registers, as a note starts, moves or ends.
NOTE_CODE = ((0xea0b, 0xea2a), (0xec5b, 0xec82), (0xed0b, 0xed92), (0xedb0, 0xedbf))
NO_OUTPUT = 0xf8  # the DAC's address when none of its outputs is selected
BEND_READ = 3000  # master clocks, more than the time from reading the bend to BENT_STORES, even with an interrupt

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


def random_flags(final_stage, numbers):
    """Sets the flags of a program at random, with its glide, and layers and splits which play the programs numbered."""
    for place in (0, 1, 4, 6, 7, 13):  # AM, sync, the three which restart, and cycling
        final_stage[place] = final_stage[place] & 127 | 0x80 * (choose.random() < 0.4)
    final_stage[5] |= 0x80 * (choose.random() < 0.25)  # mono
    final_stage[7] |= choose.randint(0, 40) * (choose.random() < 0.6)
    final_stage[8] = choose.randint(0, 1) << 7 | choose.randint(50, 70)
    for place in (9, 10, 11):
        final_stage[place] = 0x80 * (choose.random() < 0.3) | choose.choice(numbers)


def random_program(numbers=()):
    """Has its flags clear, apart from AM and sync, unless it is given the numbers of the programs it may play."""
    envelopes = [random_envelope(-63) for _ in range(3)] + [random_envelope(0)]
    final_stage = bytearray([choose.randint(0, 255), choose.randint(0, 255), choose.randint(0, 31), *random_bytes(1),
                         *(choose.randint(0, 127) for _ in range(3)), 0, 0, 0, 0, 0, *random_bytes(1),
                         choose.randint(0, 127)])
    if numbers:
        random_flags(final_stage, numbers)
    return b"".join([b"RANDOM", *envelopes, random_bytes(12), *(random_oscillator() for _ in range(3)), final_stage])


def controller_message(name, channel):
    status, *number = MESSAGES[name]
    return [status | channel, *number, choose.randint(0, 127)]


def calm_scenario(multi):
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
    settings = Settings(8 * choose.randint(-32, 31), choose.randint(0, 12), choose.random() < 0.5, MULTI if multi else OMNI)
    # A message follows the one before it on the wire.
    return Scenario(random_program(), sorted(messages, key=lambda pair: pair[0]), 7, settings)


def busy_scenario(midi_mode):
    numbers = choose.sample(range(40), 3)
    program, *others = (random_program(numbers) for _ in range(4))
    channels, keys = choose.sample(range(8), choose.randint(1, 3)), choose.sample(range(40, 84), choose.randint(3, 12))
    messages = [(0.01, controller_message(name, channel)) for channel in channels for name in MESSAGES]
    for _ in range(45):
        start, channel, key = choose.uniform(0.1, 6), choose.choice(channels), choose.choice(keys)
        lifted = start + choose.choice((0.05, 0.3, 2)) * choose.random()
        messages += [(start, [NOTE_ON | channel, key, choose.randint(1, 127)]), (lifted, [NOTE_OFF | channel, key, 0])]
    for _ in range(4):
        start, channel = choose.uniform(0.1, 6), choose.choice(channels)
        messages += [(start, [CONTROLLER | channel, SUSTAIN, 127]),
                     (start + choose.uniform(0.1, 1), [CONTROLLER | channel, SUSTAIN, 0])]
    messages += [(choose.uniform(0.3, 6), controller_message(choose.choice([*MESSAGES]), choose.choice(channels)))
                 for _ in range(10)]
    settings = Settings(8 * choose.randint(-32, 31), choose.randint(0, 12), choose.random() < 0.5, midi_mode)
    return Scenario(program, sorted(messages, key=lambda pair: pair[0]), 7, settings, dict(zip(numbers, others)))


def expected_pressures(messages, multi):
    """What the messages of pressure send to the voices of a calm scenario, in order, as pairs of voice and value."""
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


class Lockstep(NamedTuple):
    """What a scenario's log holds, and what the rules predict from it."""
    found: list  # pairs of address and byte
    expected: list  # the same, with whether each is certain
    pressures: list  # those sent to voices, as pairs of voice and value
    freed: list  # voices
    expected_freed: list
    kept_bends: int  # how many times a voice was computed with a bend other than that of its part
    seen: Counter  # the kinds of things which notes did to voices


def lockstep(log, scenario):
    """Follows a scenario's log with the rules.

    A controller which changes while a voice is computed leaves its writes uncertain for four passes: the change can reach
    the depth of the third LFO, that of the second a pass later and that of the first a pass after that, and the steps of
    the next pass start from the cutoff which results.
    """
    settings, doc = scenario.settings, new_doc()
    voices, parts = [Voice(number, doc) for number in range(8)], [Part() for _ in range(PART_COUNT)]
    allocator = Allocator(scenario.program, scenario.bank, settings.midi_mode == MONO)
    found, expected, pressures, freed, expected_freed, kept_bends, seen = [], [], [], [], [], 0, Counter()
    started, uncertain = set(), Counter()
    sustains, sustain_moved = PART_COUNT * [False], PART_COUNT * [0]  # each part's pedal, and when it last moved
    begun, pedal_lifted = deque(), deque()  # what the last event does to voices, until the log shows it
    going_up = deque()  # a key which was lifted, until the pedal has been read for it or something else happens
    computations = turns = 0
    events = [(message[0] & 0xf0, settings.part(message[0] & 15), *message[1:]) for _, message in scenario.messages]
    pressed, lifted = (iter([event[1:] for event in events if event[0] == kind]) for kind in (NOTE_ON, NOTE_OFF))
    memory = log["port"] == MEMORY
    in_voice = memory & (log["address"] >= VOICES) & (log["address"] < VOICES + 8 * VOICE_SIZE)
    # An interrupt's writes to the stack are logged under the instruction before it, so the address is needed too.
    begins = log["time"][memory & np.isin(log["pc"], BENT_STORES) & (log["address"] == BENT_PITCH)].astype(int)
    ends = log["time"][in_voice & (log["pc"] == CUTOFF_STORE)
                       & ((log["address"] - VOICES) % VOICE_SIZE == CUTOFF_STEP)].astype(int)
    changes = log["time"][memory & (np.isin(log["address"], list(CONTROLLERS))
                                    | in_voice & (log["pc"] == PRESSURE_STORE))].astype(int)
    ends = np.append(ends, begins[-1:])[:len(begins)]  # the scenario may end within a computation
    disturbed = np.searchsorted(changes, begins - BEND_READ) != np.searchsorted(changes, ends)

    def predict(voice, writes):
        expected.extend((*write, not uncertain[voice]) for write in writes)

    def hear(changes):
        """Takes what an event does to voices. Keys go up at once, and notes begin as the log shows it."""
        for change in changes:
            if not isinstance(change, Lift):
                begun.append(change)
                continue
            voice = voices[change.voice]
            voice.lift_key()
            if change.clears_pressure:
                voice.pressure = 0
            if change.released:
                voice.release()
            seen["released" if change.released else "held by the pedal"] += 1

    def finish_lift(time, pedal=None):
        """The pedal is what the OS read, which an interrupt can have changed since."""
        if going_up:
            part, key, _ = going_up.popleft()
            if pedal not in (None, sustains[part]) and time > sustain_moved[part] + MILLISECOND:
                raise LookupError(f"the pedal of part {part} was not {pedal}")
            hear(allocator.lift(part, key, sustains[part] if pedal is None else pedal))

    def begin(number):
        if not begun or begun[0].voice != number:
            raise LookupError(f"a note began on voice {number}, with {list(begun)[:1]} expected")
        change, voice = begun.popleft(), voices[number]
        if isinstance(change, Move):
            writes = voice.move(change.key, change.velocity, change.pressed)
            seen["moved" if change.pressed else "moved back"] += 1
        else:
            sounding = voice.envelope_values[3] > 0
            seen["started on a sounding voice" if sounding else "started on a silent voice"] += 1
            seen["kept its envelopes"] += sounding and not change.from_zero
            seen["from a layer or split"] += change.program is not scenario.program
            writes = voice.start(change.program, parts[change.part], change.key, change.velocity, change.from_zero,
                                 change.glide_from)
            started.add(number)
        seen["gliding"] += voice.glide.step_size != 0
        expected.extend((*write, True) for write in writes)

    for time, pc, address, port, value, _ in log.tolist():
        if port == MEMORY:
            if address in CONTROLLERS:
                part, name = CONTROLLERS[address]
                setattr(parts[part], name, value)
            elif address in SUSTAINS:
                sustains[SUSTAINS[address]], sustain_moved[SUSTAINS[address]] = value > 0, time
            elif pc == TURN_DONE and address == TURN:
                if turns % 8 in started:
                    voices[turns % 8].take_turn()
                turns += 1
            elif pc == KEY_PRESSED and address == EVENT_LAYER:
                finish_lift(time)
                hear(allocator.press(*next(pressed)))
            elif pc == KEY_LIFTED and address == EVENT_KEY:
                finish_lift(time)
                going_up.append(next(lifted))
            number, place = divmod(address - VOICES, VOICE_SIZE)
            if not 0 <= number < 8:
                continue
            voice = voices[number]
            if place == VOICE_STEEP or place == KEY_STATE and pc in (*PEDAL_READ, PEDAL_LIFTED):
                finish_lift(time, PEDAL_READ.get(pc))
            if pc == NOTE_BEGUN and place == VOICE_STEEP:
                begin(number)
            elif pc == PEDAL_LIFTED and place == KEY_STATE:
                pedal_lifted = pedal_lifted or deque(allocator.lift_pedal(allocator.seats[number].part))
                if not pedal_lifted or pedal_lifted.popleft() != number:
                    raise LookupError(f"the pedal released voice {number} out of order")
                voice.release()
                seen["released by the pedal"] += 1
            elif pc == PRESSURE_STORE and place == VOICE_PRESSURE:
                voice.pressure = value
                pressures.append((number, value))
            elif pc == PRESSURE_CLEAR and place == VOICE_PRESSURE:
                freed.append(number)
            elif pc == PHASE_STORE and place == LFO_PHASE:
                uncertain[number] = max(uncertain[number] - 1, 4 * bool(disturbed[computations]))
                computations += 1
                if number in started:
                    had_ended = voice.ended
                    predict(number, voice.compute(settings))
                    kept_bends += voice.bend != voice.part.bend - 64
                    if voice.ended and not had_ended:
                        allocator.finish(number)
                        expected_freed.append(number)
            continue
        if port not in (DOC, DAC):
            continue
        address &= 0xff
        if port == DOC and any(start <= pc <= end for start, end in NOTE_CODE):
            if pc == RUN_OSCILLATORS:
                predict(address % 32 // 3, voices[address % 32 // 3].run_oscillators())
            found.append((address, value))
        if not any(start <= pc <= end for start, end in VOICE_CODE):
            continue
        number = address % 32 // 3 if port == DOC else address % 8
        if number not in started or port == DAC and address >= NO_OUTPUT:
            continue
        voice = voices[number]
        if pc == START_PAN:
            predict(number, voice.start_pan())
        elif pc == SETTLE:
            predict(number, voice.settle())
        elif pc == JUMP:
            predict(number, voice.jump())
        elif pc == STEP:
            predict(number, voice.step())
        found.append((address, value))
    return Lockstep(found, expected, pressures, freed, expected_freed, kept_bends, seen)


KINDS = {0x00: "frequency low", 0x20: "frequency high", 0x40: "volume", TABLE: "table", CONTROL: "control", SIZE: "size",
         0xb8: "level", 0xd8: "pan", 0xe8: "resonance", 0xf0: "cutoff"}


def kind(address):
    return KINDS[address & 0xe0 if address < 0xe0 and address % 32 < SLOTS else address & 0xf8]


wrong, compared, uncertain_writes, values = [], Counter(), 0, {}
wrong_pressures, pressure_count, wrong_freed, freed_count, kept_bends, seen = [], 0, [], 0, Counter(), Counter()
for index in range(int(sys.argv[1]) if len(sys.argv) > 1 else 60):
    calm = index % 2 == 0
    scenario = calm_scenario(index % 4 == 2) if calm else busy_scenario((OMNI, MULTI, MONO)[index // 2 % 3])
    settings = scenario.settings
    machine, _ = run_scenario(library, scenario, (EVENT_KEY, VOICES + 8 * VOICE_SIZE))
    try:
        run = lockstep(machine.log(), scenario)
    except LookupError as error:
        wrong.append((index, "choice of voice", str(error)))
        continue
    kept_bends[settings.bend_held] += run.kept_bends
    freed_count += len(run.freed)
    seen += run.seen
    # The scenario may end between the end of a note and the freeing of its voice.
    if run.freed != run.expected_freed[:len(run.freed)] or len(run.expected_freed) > len(run.freed) + 1:
        wrong_freed.append(index)
    if calm:
        pressure_count += len(run.pressures)
        if run.pressures != expected_pressures(scenario.messages, settings.midi_mode == MULTI):
            wrong_pressures.append(index)
    if abs(len(run.found) - len(run.expected)) > 20:
        wrong.append((index, "lengths", len(run.found), len(run.expected)))
    for place, (write, prediction) in enumerate(zip(run.found, run.expected)):
        if write[0] != prediction[0]:
            wrong.append((index, "order", place, write, prediction))
            break
        if not prediction[2]:
            uncertain_writes += 1
            continue
        compared[kind(write[0])] += 1
        values.setdefault(kind(write[0]), set()).add(write[1])
        if write != prediction[:2]:
            wrong.append((index, kind(write[0]), place, write, prediction))
shown = {}
for failure in wrong:
    shown.setdefault(failure[1], failure)
check("the writes of random programs are those predicted, in the same order", not wrong,
      list(shown.values()) + [Counter(failure[1] for failure in wrong)] if wrong else dict(compared))
check("nine tenths of them were compared", uncertain_writes < 0.1 * sum(compared.values()), f"{uncertain_writes} were not")
variety = {name: len(seen) for name, seen in values.items()}
check("they are of every kind, with many values", len(variety) == len(KINDS) and min(variety.values()) > 12, variety)

check("a message of pressure reaches the voices of its part, or those of its key", not wrong_pressures and pressure_count > 100,
      f"{pressure_count} reached voices, wrong in {wrong_pressures}")
check("a voice is freed as its note ends", not wrong_freed and freed_count > 100,
      f"{freed_count} freed, wrong in {wrong_freed}")
check("notes did everything they can to voices", len(seen) == 10 and min(seen.values()) >= 20, dict(seen))
check("some voices kept their bend while that of their part moved", kept_bends[True] > 100 and not kept_bends[False],
      dict(kept_bends))

# A chord of eight, whose notes the OS starts one after another.
chord = [(0.1, [byte for i in range(8) for byte in (NOTE_ON, 40 + 5 * i, 100)])]
machine, _ = run_scenario(library, Scenario(random_program(), chord, 0.3), (VOICES, VOICES + 8 * VOICE_SIZE))
log = machine.log()
started = log["time"][(log["port"] == DAC) & (log["pc"] == JUMP)]
phases = log["time"][(log["port"] == MEMORY) & (log["pc"] == PHASE_STORE)
                     & ((log["address"] - VOICES) % VOICE_SIZE == LFO_PHASE)]
computed = int(((phases > started[0]) & (phases < started[-1])).sum())
spread = float(started[-1] - started[0]) / MASTER_CLOCK * 1e3
check("the notes of a chord start some 4 ms apart, and no other voice is computed meanwhile",
      len(started) == 8 and computed == 7 and 3.5 < spread / 7 < 4.5, f"{spread:.1f} ms over eight, {computed} computed")

print(f"{failures} failed")
sys.exit(failures > 0)
