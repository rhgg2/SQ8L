"""The rules of the SQ-80's envelopes and LFOs, as design/hardware-engine.md states them, with the tables of its ROM.

tests/test_rules.py confirms them against the OS as it runs.
"""
from typing import NamedTuple

from firmware import read_rom

ROM = read_rom("high")
LINEAR_VELOCITY, STEEP_VELOCITY = 0xfa1d, 0xfa9d
TIME_TABLE, SLOPE_TABLE, STEP_TABLE = 0xff1d, 0xfb9d, 0xfc9d
NOISE_TABLE, DRIFT_TABLE, SLOW_STEP_TABLE = 0xfd9d, 0xfe9d, 0xff9d  # the first two run from -128 to 127

FINAL_RELEASE_TIME = 39
SLOWEST_WHOLE_STEP = 7


def byte(address):
    return ROM[address - 0x8000]


def word(address):
    return byte(address) << 8 | byte(address + 1)


def signed(value):
    return (value + 128) % 256 - 128


# ---- envelopes ----

class Pass(NamedTuple):
    """What one service pass does to an envelope."""
    value: int  # with 8 fractional bits
    stage: int  # the segment's place among the three of a note, or FIRST_RELEASE or LAST_RELEASE
    distance: int  # of the whole segment
    overflowed: bool
    overshot: bool
    is_last: bool


FIRST_RELEASE, LAST_RELEASE = 3, 4


def segment(value, target, time, stage):
    """The passes in which an envelope goes to its target in a time of 0 to 63."""
    distance = target - (value >> 8)
    entry = byte(SLOPE_TABLE + signed(abs(distance))) - time  # a distance over 127 reads from before the table
    step = word(STEP_TABLE + 2 * ((entry + 64) % 128 - 64))  # the table runs from -64 to 63
    if step >= 1 << 15:  # the step is signed, so one this large points the other way, and mostly overflows
        step -= 1 << 16
    count = word(TIME_TABLE + 2 * time)
    for i in range(count):
        overflowed = overshot = False
        if distance:
            value += step if distance > 0 else -step
            overflowed = value != signed(value >> 8) << 8 | value & 255
            overshot = not overflowed and ((value >> 8) - target) * distance > 0
        is_last = i == count - 1
        if overflowed or overshot or is_last:
            value = target << 8
        yield Pass(value, stage, distance, overflowed, overshot, is_last)


class EnvelopeSettings:
    """The ten bytes of an envelope in a program."""

    def __init__(self, settings):
        self.levels = [signed(level) for level in settings[:3]]
        self.times = settings[3:6]
        self.release_time, self.two_part = settings[6] & 63, settings[6] >> 7
        self.velocity_depth, self.steep = settings[7] >> 1, settings[7] & 1
        self.attack_velocity, self.keyboard = settings[8:]

    def cuts(self, key, velocity):
        """How much a note takes from each of the first three times."""
        by_key = self.keyboard * 2 * max(key - 36, 0) >> 8
        return self.attack_velocity * 2 * byte(LINEAR_VELOCITY + velocity) >> 8, by_key, by_key


def note(settings, key, velocity, value=0, cycles=False):
    """The passes from the start of a note until its envelope is sustained, or ends if it cycles.

    The envelope starts from the value given.
    """
    loudness = 2 * byte((STEEP_VELOCITY if settings.steep else LINEAR_VELOCITY) + velocity)
    scale = 255 - (2 * settings.velocity_depth + settings.steep) + (2 * settings.velocity_depth * loudness >> 8)
    for stage, (level, time, cut) in enumerate(zip(settings.levels, settings.times, settings.cuts(key, velocity))):
        yield from segment(value, level * scale >> 8, max(time - cut, 0), stage)
        value = (level * scale >> 8) << 8
    if cycles and value >> 8:
        yield from release(settings, value)


def release(settings, value):
    """The passes from the release of a note until its envelope ends."""
    time = settings.release_time
    if settings.two_part:
        halfway = (value >> 9) - 12
        yield from segment(value, halfway, time, FIRST_RELEASE)
        value, time = halfway << 8, FINAL_RELEASE_TIME
    yield from segment(value, 0, time, LAST_RELEASE)


# ---- LFOs ----

TRIANGLE, SAW, SQUARE, NOISE = range(4)


class Lfo:
    """One LFO of a voice. Its phase, and its place in the table of drift, survive from one note to the next."""

    def __init__(self):
        self.phase = self.drift_place = 0
        self.start(bytes(4))
        self.arrived = True  # until a note has played, a turn does nothing

    def start(self, settings):
        """Begins a note, given the four bytes of the LFO in the program."""
        self.frequency, self.wave = settings[0] & 63, settings[0] >> 6
        self.depth, self.final_depth = 2 * (settings[1] & 63), 2 * (settings[2] & 63)
        self.rising = self.depth < self.final_depth
        self.delay, self.drifts, resets = settings[3] & 63, settings[3] >> 6 & 1, settings[3] >> 7
        self.arrived = False
        self.slow_steps = byte(SLOW_STEP_TABLE + self.frequency) if self.frequency < SLOWEST_WHOLE_STEP else 0
        if resets:
            self.phase = 0

    def step(self, source=0):
        """The work of one service pass, given the source which adds to the depth. Returns the output."""
        if self.frequency < SLOWEST_WHOLE_STEP:
            advance = self.slow_steps & 1
            self.slow_steps = self.slow_steps >> 1 | advance << 6
        else:
            advance = self.frequency - 6
        self.phase = (self.phase + advance) % 256
        return self.wave_value() * (max(source, 0) + self.depth) >> 8

    def wave_value(self):
        phase = signed(self.phase)
        if self.wave == TRIANGLE:
            return 2 * ((phase if phase >= 0 else ~phase) - 64)
        if self.wave == SAW:
            return signed(phase + 128)
        if self.wave == SQUARE:
            return 127 if phase >= 0 else 0
        return signed(byte(NOISE_TABLE + phase))

    def take_turn(self):
        """The work done for one voice in each pass: a step of the delay, or of the drift once the delay is over."""
        if self.arrived:
            if self.drifts:
                self.drift_place = signed(self.drift_place + 1)
                self.frequency += signed(byte(DRIFT_TABLE + self.drift_place))
            return
        self.depth += self.delay if self.rising else -self.delay
        if self.depth >= self.final_depth if self.rising else self.depth <= self.final_depth:
            self.depth, self.arrived = self.final_depth, True
