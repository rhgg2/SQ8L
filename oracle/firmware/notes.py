"""The rules by which the SQ-80's OS gives notes to voices, as design/hardware-engine.md states them.

tests/test_voice.py confirms them against the OS as it runs.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

VOICE_COUNT = 8
STACK_SIZE = 4


class Modes:
    """The settings of a program which bear on the choice of voices, from its 102 bytes."""

    def __init__(self, program):
        self.reuses_voice, self.mono, self.restarts_envelopes = (program[place] >> 7 for place in (92, 93, 94))
        self.split_key, self.splits_above = program[96] & 127, program[96] >> 7
        self.layer, self.split, self.split_layer = (byte & 127 if byte >> 7 else None for byte in (program[97], *program[98:100]))


class Start(NamedTuple):
    """A note begins on a voice."""
    voice: int
    program: bytes
    part: int
    key: int
    velocity: int
    from_zero: bool  # whether its envelopes start from 0, or from their values
    glide_from: int | None  # a key, or None for wherever the pitch of the voice is


class Move(NamedTuple):
    """The note of a voice changes its key, and goes on."""
    voice: int
    key: int
    velocity: int
    pressed: bool  # whether a key was pressed, or one was lifted with others still held


class Lift(NamedTuple):
    """The key of a voice goes up. The note is released, unless the sustain pedal holds it."""
    voice: int
    released: bool
    clears_pressure: bool


@dataclass
class Zone:
    """One side of the split of a part, with the keys held there from the oldest to the newest."""
    keys: list = field(default_factory=list)
    last_key: int = 0

    def press(self, key):
        self.keys = [*self.keys[1 - STACK_SIZE:], key]

    def lift(self, key):
        """Returns whether the key was the newest, or none was held."""
        if not self.keys or self.keys[-1] == key:
            self.keys = self.keys[:-1]
            return True
        places = [i for i, held in enumerate(self.keys) if held == key]
        if places:
            del self.keys[places[-1]]
        return False


@dataclass
class Seat:
    """What the allocator knows of a voice."""
    part: int = 0
    zone: Zone | None = None
    key: int = 0
    velocity: int = 0
    is_layer: bool = False
    is_mono: bool = False
    sustained: bool = False


class Allocator:
    """Gives notes to voices. The events of a performance yield what they do to voices, in order.

    A key yields once for each program it plays, and None where that does nothing to a voice, or must yet steal one.
    """

    def __init__(self, program, bank, every_part_mono=False):
        """The bank has the other programs which layers and splits may play, by their numbers."""
        self.program, self.bank, self.every_part_mono = program, bank, every_part_mono
        self.seats = [Seat() for _ in range(VOICE_COUNT)]
        self.free, self.held, self.lifted = list(range(VOICE_COUNT)), [], []  # each with the first to be taken first
        self.zones = {}

    def press(self, part, key, velocity):
        zone, programs = self.played(part, key)
        zone.press(key)
        waiting = []
        for is_layer, program in programs:
            start = self._seek(program, is_layer, part, zone, key, velocity)
            if start is None:
                waiting.append((is_layer, program))
            yield start
        zone.last_key = key
        # Voices are stolen only once both programs have looked for one, and the last key is by then the note's own.
        for is_layer, program in waiting:
            yield self._steal(program, is_layer, part, zone, key, velocity)

    def lift(self, part, key, read_pedal):
        """The pedal is read as each voice is reached."""
        zone, programs = self.played(part, key)
        was_newest = zone.lift(key)
        for is_layer, program in programs:
            yield self._lift_voice(part, zone, key, is_layer, Modes(program).mono, was_newest, read_pedal)

    def _lift_voice(self, part, zone, key, is_layer, mono, was_newest, read_pedal):
        voice = self._find(self.held, part, key, is_layer)
        if voice is None:
            return None
        seat = self.seats[voice]
        if mono and seat.is_mono and not self.every_part_mono:
            if not was_newest:
                return None
            if zone.keys:
                seat.key = zone.keys[-1]
                return Move(voice, seat.key, seat.velocity, pressed=False)
        self.held.remove(voice)
        self.lifted.append(voice)
        seat.sustained = read_pedal()
        return Lift(voice, not seat.sustained, clears_pressure=bool(mono or self.every_part_mono))

    def lift_pedal(self, part):
        """Returns the voices whose notes are released."""
        voices = [voice for voice in self.lifted if self.seats[voice].sustained and self.seats[voice].part == part]
        for voice in voices:
            self.seats[voice].sustained = self.seats[voice].is_layer = False
        return voices

    def finish(self, voice):
        """The note of a voice has ended."""
        (self.held if voice in self.held else self.lifted).remove(voice)
        seat = self.seats[voice]
        if seat.is_mono:
            seat.zone.keys = []
        seat.zone = None
        self.free.append(voice)

    def played(self, part, key):
        """The zone of a key, and the one or two programs it plays, as pairs of whether it is the layer and program."""
        modes = Modes(self.program)
        above = modes.split is not None and key >= modes.split_key
        zone = self.zones.setdefault((part, above), Zone())
        program, layer = self.program, modes.layer
        if modes.split is not None and above == modes.splits_above:
            program, layer = self.bank[modes.split], modes.split_layer
        return zone, [(False, program)] + ([(True, self.bank[layer])] if layer is not None else [])

    def _find(self, voices, part, key, is_layer):
        wanted = part, key, is_layer
        return next((v for v in voices if (self.seats[v].part, self.seats[v].key, self.seats[v].is_layer) == wanted), None)

    def _seek(self, program, is_layer, part, zone, key, velocity):
        """Starts or moves the note without stealing a voice of another key, or returns None."""
        modes = Modes(program)
        if modes.mono or self.every_part_mono:
            return self._seek_mono(program, modes, is_layer, part, zone, key, velocity)
        ending = self._find(self.lifted, part, key, is_layer)
        if ending is not None:
            others = self.lifted[self.lifted.index(ending) + 1:]
            if modes.reuses_voice or not self.free or self._find(others, part, key, is_layer) is not None:
                self.lifted.remove(ending)
                return self._start(ending, program, is_layer, part, zone, key, velocity, modes.restarts_envelopes,
                                   zone.last_key)
        if self.free:
            return self._start(self.free.pop(0), program, is_layer, part, zone, key, velocity, True, zone.last_key)
        return None

    def _seek_mono(self, program, modes, is_layer, part, zone, key, velocity):
        voice = next((v for v, seat in enumerate(self.seats) if seat.zone is zone and seat.is_layer == is_layer), None)
        if voice is None:
            if self.free:
                start = self._start(self.free.pop(0), program, is_layer, part, zone, key, velocity, True, None)
            else:
                start = self._steal(program, is_layer, part, zone, key, velocity)
        elif voice in self.lifted:
            self.lifted.remove(voice)
            start = self._start(voice, program, is_layer, part, zone, key, velocity, modes.restarts_envelopes, None)
        else:
            self.held.remove(voice)
            self.held.append(voice)
            self.seats[voice].key, self.seats[voice].velocity = key, velocity
            start = Move(voice, key, velocity, pressed=True)
        self.seats[start.voice].is_mono = True
        return start

    def _steal(self, program, is_layer, part, zone, key, velocity):
        voice = (self.lifted or self.held).pop(0)
        was_mono = self.seats[voice].is_mono
        start = self._start(voice, program, is_layer, part, zone, key, velocity, True, zone.last_key)
        self.seats[voice].is_mono = was_mono  # left as it was, so that the end of the new note may empty its zone
        return start

    def _start(self, voice, program, is_layer, part, zone, key, velocity, from_zero, glide_from):
        self.seats[voice] = Seat(part, zone, key, velocity, is_layer)
        self.held.append(voice)
        # The flag for mono leaves glides to notes which move.
        return Start(voice, program, part, key, velocity, bool(from_zero), key if Modes(program).mono else glide_from)
