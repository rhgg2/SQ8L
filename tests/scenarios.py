"""Performances of the SQ-80 made at random, the same ones in each run.

Half of them are calm: eight notes, each with a voice to itself, and many controllers. The others are busy: many notes on
few keys, with every flag of a program, layers, splits and the three ways to share parts among channels.

Both have controllers of any number, most of which the OS ignores, and an external controller which may have the number of
another.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "oracle" / "firmware"))
from firmware import MONO, MULTI, OMNI, PART_COUNT, Scenario, Settings

NOTE_OFF, NOTE_ON, KEY_PRESSURE, CONTROLLER, CHANNEL_PRESSURE = 0x80, 0x90, 0xa0, 0xb0, 0xd0
MESSAGES = {"bend": (0xe0, 0), "wheel": (CONTROLLER, 1), "external": (CONTROLLER,), "pedal": (CONTROLLER, 4),
            "volume": (CONTROLLER, 7), "pressure": (CHANNEL_PRESSURE,)}
SUSTAIN = 64
# The numbers which the OS uses, for a part, for the pedal, and to edit the program on its panel.
PART_NUMBERS, EDITING_NUMBERS = (1, 4, 7, SUSTAIN), (6, *range(96, 102))

choose = random.Random(80)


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


def random_number():
    """The number of a controller, often one which the OS uses."""
    return choose.choice((choose.randint(0, 127), choose.choice(PART_NUMBERS), choose.choice(EDITING_NUMBERS)))


def random_settings(midi_mode):
    return Settings(8 * choose.randint(-32, 31), choose.randint(0, 12), choose.random() < 0.5, midi_mode,
                    2 if choose.random() < 0.3 else random_number())


def controller_message(name, channel, settings):
    status, *number = MESSAGES[name]
    if name == "external":
        number = [settings.external_controller]
    return [status | channel, *number, choose.randint(0, 127)]


def other_controllers(channels):
    return [(choose.uniform(0.1, 6.5), [CONTROLLER | choose.choice(channels), random_number(), choose.randint(0, 127)])
            for _ in range(40)]


def calm_scenario(multi):
    settings = random_settings(MULTI if multi else OMNI)
    messages = [(0.01, controller_message(name, channel, settings)) for channel in range(PART_COUNT) for name in MESSAGES]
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
        messages.append((choose.uniform(0.3, 6), controller_message(choose.choice([*MESSAGES]), channel, settings)))
    messages += other_controllers(range(PART_COUNT))
    # A message follows the one before it on the wire.
    return Scenario(random_program(), sorted(messages, key=lambda pair: pair[0]), 7, settings)


def busy_scenario(midi_mode):
    settings, numbers = random_settings(midi_mode), choose.sample(range(40), 3)
    program, *others = (random_program(numbers) for _ in range(4))
    channels, keys = choose.sample(range(8), choose.randint(1, 3)), choose.sample(range(40, 84), choose.randint(3, 12))
    messages = [(0.01, controller_message(name, channel, settings)) for channel in channels for name in MESSAGES]
    for _ in range(45):
        start, channel, key = choose.uniform(0.1, 6), choose.choice(channels), choose.choice(keys)
        lifted = start + choose.choice((0.05, 0.3, 2)) * choose.random()
        messages += [(start, [NOTE_ON | channel, key, choose.randint(1, 127)]), (lifted, [NOTE_OFF | channel, key, 0])]
    for _ in range(4):
        start, channel = choose.uniform(0.1, 6), choose.choice(channels)
        messages += [(start, [CONTROLLER | channel, SUSTAIN, 127]),
                     (start + choose.uniform(0.1, 1), [CONTROLLER | channel, SUSTAIN, 0])]
    messages += [(choose.uniform(0.3, 6), controller_message(choose.choice([*MESSAGES]), choose.choice(channels), settings))
                 for _ in range(10)]
    messages += other_controllers(channels)
    return Scenario(program, sorted(messages, key=lambda pair: pair[0]), 7, settings, dict(zip(numbers, others)))


def random_scenario(index):
    """Calm for an even index."""
    if index % 2 == 0:
        return calm_scenario(index % 4 == 2)
    return busy_scenario((OMNI, MULTI, MONO)[index // 2 % 3])
