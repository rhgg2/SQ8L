"""The rules by which the SQ-80's OS takes the modulation sources of a voice to the bytes it writes, as
design/hardware-engine.md states them, for a voice which plays one note.

tests/test_voice.py confirms them against the OS as it runs.
"""
from collections import deque
from dataclasses import dataclass

from firmware import read_rom
from rules import LINEAR_VELOCITY, STEEP_VELOCITY, EnvelopeSettings, Lfo, byte, note, release, signed

LOW_ROM = read_rom("low")
# In the low ROM: the zones of each wave, the settings of each zone, and the frequencies by 1/16 semitone.
ZONES, ZONE_SETTINGS, FREQUENCIES = 0x1000, 0x14b0, 0x7000
VOLUME_TABLE, LEVEL_TABLE = 0xf99d, 0xf91d

(LFO, ENVELOPE, VELOCITY, STEEP, KEY, KEY_SCALED, WHEEL, PEDAL, EXTERNAL, PRESSURE,
 OFF) = 0, 3, 7, 8, 9, 10, 11, 12, 13, 14, 15

FREQUENCY_LOW, FREQUENCY_HIGH, VOLUME = 0x00, 0x20, 0x40  # in the DOC, plus the slot
LEVEL, PAN, RESONANCE, CUTOFF = 0xb8, 0xd8, 0xe8, 0xf0  # in the DAC, plus the voice


def signed_word(value):
    return (value + 0x8000) % 0x10000 - 0x8000


def clamp(value, highest):
    return min(max(value, 0), highest)


def frequency_entry(index):
    return LOW_ROM[FREQUENCIES + 2 * index] << 8 | LOW_ROM[FREQUENCIES + 2 * index + 1]


def frequency(pitch):
    """The DOC's frequency for a pitch in 1/256 semitone."""
    if pitch < -0x8000:  # a sum this low wraps, while one over 0x7fff is brought down by octaves
        pitch += 0x10000
    if pitch < 0:
        return frequency_entry(0)
    while pitch > 0x7fff:
        pitch -= 12 * 256
    place = pitch >> 3
    after = place >> 1
    # Before the table are the registers of the floppy controller, which are 0 in the oracle.
    before = frequency_entry(after - 1) if after else 0
    return before + frequency_entry(after) >> 1 if place & 1 else before


class Oscillator:
    """The settings of an oscillator which bear on its pitch and volume, from its ten bytes in a program."""

    def __init__(self, settings, key):
        semitones, fine, pitch_sources, *pitch_amounts, wave, volume, volume_sources = settings[:8]
        volume_amounts = settings[8:]
        self.pitch_slots = [(pitch_sources & 15, signed(pitch_amounts[0])), (pitch_sources >> 4, signed(pitch_amounts[1]))]
        self.volume_slots = [(volume_sources & 15, signed(volume_amounts[0])), (volume_sources >> 4, signed(volume_amounts[1]))]
        self.volume = volume & 127
        if not volume & 128:
            self.volume, self.volume_slots = 0, []
        zone = (min(signed(semitones) + key - 36, 127) & 255) >> 3
        settings_place = ZONE_SETTINGS + 4 * LOW_ROM[ZONES + 16 * wave + zone]
        zone_semitones, zone_fine = LOW_ROM[settings_place + 2:settings_place + 4]
        semitones = signed(semitones + zone_semitones - 36)
        if semitones < 24:
            # The DOC's resolution takes up whole octaves, but no more than three below the first.
            for _ in range(3):
                if semitones < 0:
                    semitones += 12
            semitones += 12
        self.offset = (semitones << 8) + fine + zone_fine


@dataclass
class Part:
    """The controllers shared by the voices of one part."""
    bend: int = 64  # the upper 7 bits
    wheel: int = 0
    pedal: int = 0
    external: int = 0
    pressure: int = 0  # taken by a voice as its note starts
    volume: int = 127


class Stepped:
    """A value which goes to each new target in four equal steps."""

    def __init__(self, value):
        self.reached, self.step_size = value << 8, 0

    def aim(self, target):
        self.step_size = target - (self.reached >> 8) << 6

    def step(self):
        self.reached += self.step_size
        return self.reached >> 8


class Voice:
    """A voice, from the start of its note. Its methods return the writes they make, as pairs of address and byte."""

    def __init__(self, number, calibration=0):
        self.number, self.calibration = number, calibration
        self.lfos = [Lfo() for _ in range(3)]
        self.sources = 16 * [0]
        self.volumes, self.pan = 3 * [0], 0
        self.level, self.filter = Stepped(0), Stepped(0)

    def start(self, program, part, key, velocity):
        self.part, self.key, self.key_down = part, key, True
        self.pressure = part.pressure
        self.sources[VELOCITY], self.sources[STEEP] = velocity, byte(STEEP_VELOCITY + velocity)
        self.sources[KEY], self.sources[KEY_SCALED] = key, 4 * min(max(key - 64, -32), 31)
        self.envelope_settings = [EnvelopeSettings(program[6 + 10 * i:16 + 10 * i]) for i in range(4)]
        self.envelopes = [deque(note(settings, key, velocity)) for settings in self.envelope_settings]
        self.envelope_values = 4 * [0]
        self.lfo_sources = []
        for i, lfo in enumerate(self.lfos):
            settings = program[46 + 4 * i:50 + 4 * i]
            lfo.start(settings)
            self.lfo_sources.append((settings[1] >> 6) << 2 | settings[2] >> 6)
        self.oscillators = [Oscillator(program[58 + 10 * i:68 + 10 * i], key) for i in range(3)]
        (final, cutoff, resonance, filter_sources, filter_1, filter_2, tracking), pan, pan_amount = \
            program[88:95], program[100], program[101]
        rotated = (self.number % 2 == 0) != bool(cutoff >> 7)
        self.slots = [3 * self.number + place for place in ((1, 2, 0) if rotated else (0, 1, 2))]
        self.final = 2 * final + 3 & 255
        self.cutoff, self.resonance = cutoff & 127, 4 * resonance & 255
        self.filter_slots = [(filter_sources & 15, signed(2 * filter_1)), (filter_sources >> 4, signed(2 * filter_2))]
        self.tracking = 2 * tracking & 255
        self.pan_centre, self.pan_slot = pan & 0xf0, (pan & 15, signed(2 * pan_amount))

    def lift_key(self):
        """The key goes up, though the pedal may keep the note from its release."""
        self.key_down = False

    def release(self):
        self.envelopes = [deque(release(*pair)) for pair in zip(self.envelope_settings, self.envelope_values)]

    def finish(self):
        """The voice is freed, soon after its note ends. Messages to its part can still give it a pressure."""
        self.pressure = 0

    @property
    def ended(self):
        return not self.envelopes[3] and self.envelope_values[3] == 0

    def modulation(self, slot):
        source, amount = slot
        return self.sources[source] * amount

    def compute(self, settings):
        """The first half of the voice's work in a pass, and the first work of a note."""
        self.sources[WHEEL:OFF] = self.part.wheel, self.part.pedal, self.part.external, self.pressure
        if self.key_down or not settings.bend_held:
            self.bend = self.part.bend - 64
        bend = (64 if self.bend == 63 else self.bend) * 4 * settings.bend_range + settings.tuning
        for i, lfo in enumerate(self.lfos):
            self.sources[LFO + i] = lfo.step(self.sources[self.lfo_sources[i]])
        self.step_envelopes()
        writes = []
        for i, (slot, oscillator) in enumerate(zip(self.slots, self.oscillators)):
            pitch = signed_word(bend + (self.key << 8) + sum(self.modulation(s) >> 1 for s in oscillator.pitch_slots))
            rate = frequency(pitch + oscillator.offset)
            modulation = signed_word(sum(map(self.modulation, oscillator.volume_slots)))
            volume = byte(VOLUME_TABLE + clamp((modulation >> 7) + oscillator.volume, 127))
            writes += [(FREQUENCY_LOW + slot, rate & 255), (FREQUENCY_HIGH + slot, rate >> 8),
                       (VOLUME + slot, self.volumes[i] + volume >> 1)]
            self.volumes[i] = volume
        self.aim()
        self.pan_goal = clamp((signed_word(2 * self.modulation(self.pan_slot)) >> 8) + self.pan_centre, 255)
        return writes

    def start_pan(self):
        """Follows compute in each pass, but not at the start of a note."""
        return [(PAN + self.number, self.pan + self.pan_goal >> 1)]

    def step_envelopes(self):
        for i, envelope in enumerate(self.envelopes):
            if not envelope:
                continue
            self.envelope_values[i] = value = envelope.popleft()
            self.sources[ENVELOPE + i] = value >> 8
            if i == 3 and self.ended:
                self.resonance, self.pan_slot = 0, (OFF, 0)

    def aim(self):
        """Finds the level and cutoff to which the next four steps go."""
        loudness = 2 * max(self.sources[ENVELOPE + 3], 0) * self.part.volume >> 8
        self.level_goal = byte(LEVEL_TABLE + (loudness * self.final >> 8))
        modulation = signed_word(sum(map(self.modulation, self.filter_slots))) + self.tracking * self.sources[KEY]
        cutoff = (modulation >> 8) + self.cutoff
        if modulation > 0x7fff or cutoff > 127:
            self.cutoff_goal = 255
        elif cutoff < 0:
            self.cutoff_goal = 0
        else:
            self.cutoff_goal = min((modulation >> 7) + 2 * self.cutoff + self.calibration, 255)
        self.level.aim(self.level_goal)
        self.filter.aim(self.cutoff_goal)

    def settle(self):
        """The second half, about half a pass later."""
        self.pan = self.pan_goal
        return [*((VOLUME + slot, volume) for slot, volume in zip(self.slots, self.volumes)),
                (RESONANCE + self.number, self.resonance), (PAN + self.number, self.pan)]

    def jump(self):
        """The end of the start of a note, at which the level and cutoff take their values at once."""
        self.level, self.filter = Stepped(self.level_goal), Stepped(self.cutoff_goal)
        return [(LEVEL + self.number, self.level_goal), (CUTOFF + self.number, self.cutoff_goal)]

    def step(self):
        """One of the four steps of level and cutoff in a pass."""
        return [(LEVEL + self.number, self.level.step()), (CUTOFF + self.number, self.filter.step())]

    def take_turn(self):
        for lfo in self.lfos:
            lfo.take_turn()
