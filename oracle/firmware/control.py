"""The control half: from a program, settings and MIDI bytes to the timed writes of the SQ-80's OS.

The rules in rules.py, voice.py and notes.py say what is written. The clock says when, and here the rules tell it which
way the OS's code goes. An address below is a place in that code, which oracle/NOTES.md maps.

tests/test_clock.py confirms the whole against the OS.
"""
from collections import deque
from typing import NamedTuple

from clock import BYTE_TIME, Walker
from firmware import MASTER_CLOCK, MONO, MULTI, PART_COUNT
from notes import Allocator, Lift, Modes, Move
from rules import signed
from voice import ENVELOPE, FIRST_ONE_SHOT_WAVE, Part, Voice, new_doc

START, TIMER_START = 0xea54, 4104  # where a scenario starts, and the first time that its timer interrupts
GRID_OFFSET = 4  # master clocks from a time at which the DOC can be written to the start
DISPLAY, EVENTS, CONTROLLERS, VOICES = range(4)  # the tasks, in the order in which the OS looks for one to run
TASKS = {0x0b4f: DISPLAY, 0x0b5e: EVENTS, 0x0b6d: CONTROLLERS}
WAITING_AT = {DISPLAY: 0x7121, EVENTS: 0x7a40, CONTROLLERS: 0xd9d7}
HALF_PASS_TICKS = 5  # the least time of half a pass, in milliseconds
MOST_MESSAGES = 3  # which had waited at once before the start
SCAN_COUNTDOWN = 192

PRESS, LIFT, LIFT_PEDAL, PRESSURE, SHOW = 0x7a52, 0x7ae1, 0x7b62, 0x7c65, 0x80e0  # what is done with a message
FROM_ZERO, KEEPING, MOVING, FREEING = 0xe9e9, 0xe9e4, 0xf37e, 0x7b2b
PARSERS = 0x9091  # a table of where the first byte after each status goes
NOTE_OFF_BYTES, NOTE_ON_BYTES, CONTROLLER_BYTES, BEND_BYTES = 0x8d48, 0x8d99, 0x8dd3, 0x8ed5
IGNORED_VALUE = 0x8f81
BASE_CHANNEL = 0

NO_PASS, RISING, FALLING, LEVEL_PASS = 0xedcb, 0xedcf, 0xedef, 0xedfe
NEXT_STAGES = (0xee0f, 0xee35, 0xee5b, 0xee92, 0xeea0)  # by the stage which has ended
WAVES = (0xf30c, 0xf31b, 0xf31f, 0xf314)
TURN_RISING, TURN_FALLING, TURN_IDLE, TURN_DRIFTING = 0xf332, 0xf343, 0xf36a, 0xf36b
NO_GLIDE, GLIDE_UP, GLIDE_DOWN = 0xf479, 0xf429, 0xf451
SCANS = (0xf4d0, 0xf51d, 0xf553, 0xf5c0)  # what a quarter of a pass does with the wheels and sliders, in turn

# Branches which always go one way here, as the sequencer, the panel, the keyboard and the cartridge are idle, no voice has
# a calibration, the OS has messages to spare, and the panel is not on the page where MIDI edits the program.
TAKEN = (0x7a96, 0x7aad, 0x7b79, 0x7ba5, 0x7c00, 0x7c0d, 0x80e4, 0x8423, 0x8480, 0x84b4, 0x850e, 0x8c3a, 0x8cae,
         0x8cbf, 0x8cf9, 0x8d1b, 0x8d6b, 0x8d8c, 0x8e1c, 0x8eda, 0x8f36, 0x99ec, 0x99f3, 0x99fe, 0x9a18, 0x9a39, 0xeae5,
         0xeaf3, 0xeb04, 0xeb11, 0xf077, 0xf08a, 0xf4e4, 0xf4f4, 0xf4f8, 0xf4fd, 0xf523, 0xf531, 0xf559, 0xf567,
         0xf5c5, 0xf5d3)
NOT_TAKEN = (0x7ad7, 0x7ea7, 0x8453, 0x84d8, 0x8549, 0x8c32, 0x8c36, 0x8c61, 0x8cd6, 0x8d2a, 0x8e16, 0x8f10, 0x8f54,
             0x8f58, 0x8f8c, 0x8fae, 0x8fb4, 0x99b7, 0xeae7, 0xf4ef)

WRITES = (0xea12, 0xea1d, 0xea28, 0xea32, 0xea3d, 0xec60, 0xec70, 0xec80, 0xed41, 0xed89, 0xed8f, 0xedb7, 0xedba,
          0xedbd, 0xf188, 0xf18b, 0xf197, 0xf1a5, 0xf1b1, 0xf1ba, 0xf1c3, 0xf1ce, 0xf1d6, 0xf1f0, 0xf1fd)
DAC_WRITES = (0xea32, 0xea3d, 0xf1a5, 0xf1ce, 0xf1d6, 0xf1f0, 0xf1fd)
DOC_READS = (0xea0b, 0xea18, 0xea23, 0xec5b, 0xec6b, 0xec7b, 0xed7d, 0xf193, 0xf201)


class Task:
    def __init__(self, waiting_at=None):
        self.blocked = waiting_at is not None
        self.stack = [waiting_at] if waiting_at else []
        self.queue, self.message, self.timer = deque(), None, 0


class Message(NamedTuple):
    """What an interrupt asks of a task."""
    action: int
    part: int
    key: int | None = None  # None for the pressure of a whole channel
    value: int = 0


class ControlHalf(Walker):
    def __init__(self, code, scenario):
        self.settings, self.mode = scenario.settings, scenario.settings.midi_mode
        doc = new_doc()
        self.voices = [Voice(number, doc) for number in range(8)]
        self.parts, self.sustained = [Part() for _ in range(PART_COUNT)], PART_COUNT * [False]
        self.allocator = Allocator(scenario.program, scenario.bank, self.mode == MONO)
        self.tasks = [Task(WAITING_AT.get(i)) for i in range(4)]
        self.running, self.messages, self.most_messages = VOICES, 0, MOST_MESSAGES
        self.message = self.part_in_register = None
        self.scan, self.scan_countdown = 1, SCAN_COUNTDOWN
        self.quarter = False  # whether the next pair of voices ends a quarter of a pass
        self.turn = self.place = 0
        super().__init__(code, START, TIMER_START, arrivals(scenario.messages), self._ways(), self._actions(), {*WRITES},
                         {*WRITES, *DOC_READS} - {*DAC_WRITES}, GRID_OFFSET)
        self.stack = self.tasks[VOICES].stack

    # ---- the tables ----

    def _ways(self):
        ways = {address: lambda: True for address in TAKEN} | {address: lambda: False for address in NOT_TAKEN}
        for table in (self._loop_ways, self._voice_ways, self._envelope_ways, self._start_ways, self._message_ways,
                      self._choice_ways, self._lift_ways):
            ways |= table()
        return ways

    def _actions(self):
        actions = {}
        for table in (self._loop_actions, self._voice_actions, self._start_actions, self._message_actions,
                      self._choice_actions, self._lift_actions, self._register_actions):
            for address, action in table().items():
                actions.setdefault(address, []).append(action)
        return actions

    def put(self, **values):
        """An action which sets fields."""
        return lambda: self.__dict__.update(values)

    def add(self, name, amount=1):
        """An action which counts."""
        return lambda: setattr(self, name, getattr(self, name) + amount)

    # ---- the voice loop, and the change of tasks ----

    def _loop_ways(self):
        return {
            0xea6d: lambda: self.quarter, 0xeaa7: lambda: self.quarter,
            0xea74: lambda: SCANS[self.scan], 0xeaae: lambda: SCANS[self.scan],
            0xea81: lambda: self.place < 8, 0xeabb: lambda: self.place < 8,
            0xead5: lambda: self.turn < 8,
            0xf1e5: lambda: self.stepping < 8,
            0xf23b: lambda: self.turn_way(0), 0xf23e: lambda: self.turn_way(1), 0xf243: lambda: self.turn_way(2),
            0xf332: lambda: self.lfo.depth + self.lfo.delay > 127,
            0xf33a: lambda: self.lfo.depth + self.lfo.delay >= self.lfo.final_depth,
            0xf343: lambda: self.lfo.depth < self.lfo.delay,
            0xf34b: lambda: self.lfo.depth - self.lfo.delay <= self.lfo.final_depth,
            0xf354: lambda: not self.lfo.drifts,
            0xf5a0: lambda: self.scan_countdown != 0,
            0x8402: lambda: self.tasks[self.candidate].blocked,
            0x8429: lambda: not self.tasks[self.running].queue,
            0x8433: lambda: bool(self.tasks[self.running].queue),
            0x848a: lambda: self.messages <= self.most_messages,
            0x84b8: lambda: not self.receiver.queue,
            0x84d0: lambda: not self.receiver.blocked,
            0x84f5: lambda: not self.tasks[self.ticking].timer,
            0x84f9: lambda: self.tasks[self.ticking].timer > 0,
            0x8504: lambda: self.ticking < 4,
            0x712a: lambda: SHOW, 0xd9d7: lambda: 0xd9e5, 0x7a40: lambda: self.tasks[EVENTS].message.action,
            0x85b4: lambda: self.called,
        }

    def _loop_actions(self):
        return {
            0xea4d: self.put(turn=0),
            0xea54: self.put(place=0), 0xea8e: self.put(place=0),
            0xea5d: lambda: self.attend(0), 0xea66: lambda: self.attend(1),
            0xea93: lambda: self.attend(0), 0xea9a: lambda: self.attend(1),
            0xea70: self.end_pair, 0xeaaa: self.end_pair,
            0xea81: self.add("place", 2), 0xeabb: self.next_pair,
            0xf1ab: lambda: self.outbox.extend(self.voice.settle()),
            0xf1de: self.put(stepping=0), 0xf1e5: self.step_levels,
            0xeacb: self.end_turn,
            0xf4d0: self.put(scan=1), 0xf51d: self.put(scan=2), 0xf553: self.put(scan=3), 0xf5c0: self.put(scan=0),
            0xf5a0: self.count_scans,
            0x83ff: self.put(candidate=0), 0x841e: self.add("candidate"), 0x8406: self.change_task,
            0x8433: self.take_message, 0x8444: self.block,
            0x8464: lambda: setattr(self.tasks[self.running], "timer", HALF_PASS_TICKS),
            0x847d: self.add("messages"), 0x849b: lambda: setattr(self, "most_messages", self.messages),
            0x84a3: self.add("messages", -1),
            0x84b8: self.find_receiver, 0x84c8: lambda: self.receiver.queue.append(self.message),
            0x84d6: self.wake, 0x84df: lambda: self.receiver.queue.append(self.message),
            0x99e6: self.acknowledge_timer,
            0x84f2: self.put(ticking=0), 0x84f9: self.tick, 0x8504: self.add("ticking"),
        }

    def attend(self, offset):
        self.voice = self.voices[self.place + offset]

    def next_pair(self):
        self.place += 2
        if self.place < 8:
            self.attend(0)

    def end_pair(self):
        self.quarter = not self.quarter

    def step_levels(self):
        self.outbox.extend(self.voices[self.stepping].step())
        self.stepping += 1

    def turn_way(self, number):
        self.lfo = lfo = self.voices[self.turn].lfos[number]
        if lfo.arrived:
            return TURN_DRIFTING if lfo.drifts else TURN_IDLE
        return TURN_RISING if lfo.rising else TURN_FALLING

    def end_turn(self):
        self.voices[self.turn].take_turn()
        self.turn += 1

    def count_scans(self):
        self.scan_countdown = (self.scan_countdown - 1) % 256

    def change_task(self):
        self.running = self.candidate
        self.stack = self.tasks[self.running].stack

    def take_message(self):
        task = self.tasks[self.running]
        task.message = task.queue.popleft()

    def block(self):
        self.tasks[self.running].blocked = True

    def find_receiver(self):
        """The call is followed by the address of the task which gets the message."""
        self.receiver = self.tasks[TASKS[self.code.word(self.stack[-1])]]
        self.stack[-1] += 2

    def wake(self):
        self.receiver.message, self.receiver.blocked = self.message, False

    def tick(self):
        self.tasks[self.ticking].timer -= 1

    # ---- the computing of a voice ----

    def _voice_ways(self):
        # The sign of an amount is tried in two places, for a negative source and for any other.
        amounts = (0xf0a1, 0xf0c4, 0xf10f, 0xf134, 0xeff3, 0xf024, 0xf047, 0xf0b1, 0xf0d4, 0xf11f, 0xf144, 0xf001, 0xf034, 0xf057)
        sources = (0xf2d6, 0xf09c, 0xf0bf, 0xf10a, 0xf12f, 0xefee, 0xf01f, 0xf042)
        ways = {address: lambda: self.product.source >= 0 for address in sources}
        ways |= {address: lambda: self.product.amount >= 0 for address in amounts}
        return ways | {
            0xf3fd: lambda: not self.settings.bend_held, 0xf403: lambda: self.voice.key_down,
            0xf416: lambda: self.voice.bend >= 0, 0xf41d: lambda: self.voice.bend != 63,
            0xf423: self.glide_way,
            0xf42b: lambda: self.next_glide_key() < self.voice.glide.goal,
            0xf451: lambda: self.next_glide_key() >= self.voice.glide.goal,
            0xf2e1: lambda: self.lfo.frequency > 6, 0xf2e8: lambda: not self.lfo.slow_steps & 0x40,
            0xf309: lambda: WAVES[self.lfo.wave],
            0xf30c: lambda: signed(self.lfo.phase) >= 0, 0xf31f: lambda: signed(self.lfo.phase) >= 0,
            0xf326: lambda: self.lfo.wave_value() >= 0,
            0xeda8: lambda: not (self.voice.passes[3] and self.voice.ended),
            0xf0e0: lambda: self.voice.volume_modulation >= 0,
            0xf0e4: lambda: self.voice.volume_modulation >= -0x4000, 0xf0f3: lambda: self.voice.volume_modulation < 0x4000,
            0xf0eb: lambda: self.volume() >= 0, 0xf0fb: lambda: self.volume() <= 127,
            0xf150: lambda: self.wrapped_pitch() >= 0,
            0xf15b: lambda: self.wrapped_pitch() != self.voice.pitch, 0xf164: self.lower_pitch,
            0xf169: lambda: self.wrapped_pitch() >> 3 & 1 if self.pitch is None else self.pitch >> 3 & 1,
            0xefcb: lambda: self.voice.sources[ENVELOPE + 3] >= 0,
            0xf00c: lambda: self.voice.pan_modulation >= 0,
            0xf010: lambda: self.voice.pan_modulation + self.voice.pan_centre >= 0,
            0xf017: lambda: self.voice.pan_modulation + self.voice.pan_centre <= 255,
            0xf063: lambda: self.voice.filter_modulation > 0x7fff,
            0xf072: lambda: self.cutoff() <= 127, 0xf080: lambda: self.cutoff() >= 0,
        }

    def _voice_actions(self):
        reads = (0xf40e, 0xf409, 0xf0bf, 0xf0e0, 0xf12f, 0xf150, 0xefd4, 0xefee, 0xf00c, 0xf01f, 0xf042, 0xf063)
        second_reads = (0xf0b7, 0xf0da, 0xf125, 0xf14a, 0xf006, 0xf03a, 0xf05d)
        return {address: self.read for address in reads} | {address: self.read_again for address in second_reads} | {
            0xf3fd: self.begin_voice, 0xf2d6: self.read_lfo, 0xed93: self.step_envelopes, 0xf09c: self.read_oscillator,
            0xf10a: self.read_pitch,
            0xf19b: lambda: self.outbox.extend(self.voice.start_pan()),
            0xed96: self.put(envelope=1), 0xed9c: self.put(envelope=2), 0xeda2: self.put(envelope=3),
        }

    def begin_voice(self):
        self.computation = self.voice.computing(self.settings)
        self.lfo_number = self.oscillator = -1

    def read(self):
        """Takes the computation up to its next reading, and what it wrote before that."""
        self.product = next(self.computation)
        self.outbox.extend(self.voice.writes)
        self.voice.writes.clear()

    def read_again(self):
        self.product.second_source = self.voice.source(self.voice.reading)

    def read_lfo(self):
        self.read()
        self.lfo_number += 1
        self.lfo = self.voice.lfos[self.lfo_number]

    def step_envelopes(self):
        self.read()
        self.envelope = 0

    def read_oscillator(self):
        self.read()
        self.oscillator += 1

    def read_pitch(self):
        self.read()
        self.pitch = None

    def glide_way(self):
        step_size = self.voice.glide.step_size
        return NO_GLIDE if not step_size else GLIDE_UP if step_size > 0 else GLIDE_DOWN

    def next_glide_key(self):
        glide = self.voice.glide
        return (glide.position + glide.step_size) % 0x10000 >> 8

    def volume(self):
        return (self.voice.volume_modulation >> 7) + self.voice.oscillators[self.oscillator].volume

    def cutoff(self):
        return (self.voice.filter_modulation >> 8) + self.voice.cutoff

    def wrapped_pitch(self):
        return (self.voice.pitch + 0x8000) % 0x10000 - 0x8000

    def lower_pitch(self):
        """Takes octaves from a pitch above the table, and says whether it is still above."""
        self.pitch = (self.voice.pitch if self.pitch is None else self.pitch) - 12 * 256
        return self.pitch > 0x7fff

    # ---- envelopes ----

    def _envelope_ways(self):
        return {
            0xed93: self.envelope_way, 0xed96: self.envelope_way, 0xed9c: self.envelope_way, 0xeda2: self.envelope_way,
            0xedcf: lambda: self.passing().overflowed, 0xedef: lambda: self.passing().overflowed,
            0xedd5: lambda: not self.passing().overshot, 0xedf5: lambda: not self.passing().overshot,
            0xedde: lambda: not self.passing().is_last, 0xedfe: lambda: not self.passing().is_last,
            0xede6: lambda: NEXT_STAGES[self.passing().stage], 0xee06: lambda: NEXT_STAGES[self.passing().stage],
            0xee0f: lambda: self.time_left(1) >= 0, 0xee1e: lambda: self.envelope_settings().levels[1] >= 0,
            0xee35: lambda: self.time_left(2) >= 0, 0xee44: lambda: self.envelope_settings().levels[2] >= 0,
            0xee5b: lambda: not self.voice.envelope_values[self.envelope] >> 8, 0xee5f: lambda: self.voice.cycles,
            0xee6e: lambda: self.envelope_settings().two_part,
            0xef7e: lambda: self.coming().distance != 0, 0xef8c: lambda: self.coming().distance > 0,
            0xeeaa: lambda: self.voice.cycles,
            0xeeea: lambda: self.voice.key >= 36, 0xef23: lambda: not self.envelope_settings().steep,
            0xef50: lambda: self.time_left(0) >= 0, 0xef67: lambda: self.envelope_settings().levels[0] >= 0,
        }

    def passing(self):
        return self.voice.passes[self.envelope]

    def coming(self):
        return self.voice.envelopes[self.envelope][0]

    def envelope_settings(self):
        return self.voice.envelope_settings[self.envelope]

    def envelope_way(self):
        passing = self.passing()
        if not passing:
            return NO_PASS
        return LEVEL_PASS if not passing.distance else RISING if passing.distance > 0 else FALLING

    def time_left(self, stage):
        settings = self.envelope_settings()
        return settings.times[stage] - settings.cuts(self.voice.start_key, self.voice.start_velocity)[stage]

    # ---- the start of a note, or its move to another key ----

    def _start_ways(self):
        return {
            0xe9e4: lambda: not self.program[94] >> 7,
            0xf37e: lambda: not self.retuned, 0xf38b: lambda: not self.program[93] >> 7,
            0xf396: lambda: self.voice.key >= 32, 0xf3b4: lambda: self.voice.key <= 95,
            0xf3ba: lambda: not self.voice.glide_time, 0xf3c6: lambda: self.voice.glide.distance != 0,
            0xf3df: lambda: self.voice.glide.distance <= 0,
            0xeb48: lambda: not self.program[89] >> 7,
            0xebaf: lambda: self.voice.number % 2 == 0, 0xebc1: lambda: self.voice.number % 2 == 1,
            0xebda: lambda: not self.program[88] >> 7, 0xebed: lambda: not self.program[95] >> 7,
            0xecb3: lambda: self.next_oscillator().is_on,
            0xed0b: lambda: signed(self.tuned().semitones) + self.tuning_key - 36 <= 127,
            0xed13: lambda: self.tuned().wave < FIRST_ONE_SHOT_WAVE,
            0xed24: lambda: self.tuned().transposition < 0, 0xed4b: lambda: self.tuned().transposition < 24,
            0xed54: lambda: self.raised(1) >= 0, 0xed59: lambda: self.raised(2) >= 0,
            0xed61: lambda: not self.tuned().fine_carries,
            0xed72: lambda: self.voice.slots[self.tuning] != 0, 0xed7d: lambda: not self.tuned().size >> 7,
            0xf265: lambda: self.lfo.wave < 2, 0xf26a: lambda: not self.lfo.wave & 1, 0xf277: lambda: not self.lfo.wave & 1,
            0xf282: lambda: self.lfo.frequency > 6, 0xf295: lambda: not self.lfo.rising,
            0xf2c3: lambda: not self.program[49 + 4 * self.lfo_number] >> 7,
        }

    def _start_actions(self):
        return {
            0xeeaa: self.put(envelope=0), 0xeeb2: self.put(envelope=1),
            0xeeb8: self.put(envelope=2), 0xeebe: self.put(envelope=3),
            0xeeea: self.put(envelope=0), 0xef04: self.put(envelope=1),
            0xef0c: self.put(envelope=2), 0xef14: self.put(envelope=3),
            0xeb48: self.put(tuning=-1), 0xec8b: self.put(tuning=-1), 0xed0b: self.add("tuning"),
            0xf211: self.put(lfo_number=-1), 0xf265: self.start_lfo,
            0xea06: lambda: self.outbox.extend(self.voice.run_oscillators()),
            0xea2e: lambda: self.outbox.extend(self.voice.jump()),
        }

    def next_oscillator(self):
        return self.voice.oscillators[self.tuning + 1]

    def tuned(self):
        return self.voice.oscillators[self.tuning]

    def raised(self, octaves):
        """The transposition of an oscillator below the first octave, raised by some. Its first sum has 8 bits."""
        return signed(self.tuned().transposition) + 12 * octaves

    def start_lfo(self):
        self.lfo_number += 1
        self.lfo = self.voice.lfos[self.lfo_number]

    # ---- the part in the register X while a message is dealt with, which an interrupt can see ----

    def _register_actions(self):
        load, clear = lambda: self.load_part(EVENTS), self.put(part_in_register=None)
        return {0x7125: lambda: self.load_part(DISPLAY),
                0x7a55: load, 0x7e00: load, 0x7f34: load, 0x7c65: load, 0x7b62: load, 0x7b88: load,
                0x7a9f: clear, 0x7c3d: clear, 0x7e12: clear, 0xeeaa: clear, 0xf399: clear, 0x842f: clear}

    def load_part(self, task):
        self.part_in_register = self.tasks[task].message.part

    # ---- the bytes of MIDI ----

    def _message_ways(self):
        return {
            0x853d: lambda: not self.byte_waits,
            0x8cb3: lambda: self.byte >> 7, 0x8cb6: lambda: self.parser,
            0x8cd8: lambda: self.mode == MULTI, 0x8ceb: lambda: self.mode != MONO,
            0x8d4d: lambda: self.channel_part != 0, 0x8daf: lambda: self.channel_part != 0,
            0x8d9e: lambda: self.byte != 0,
            0x8dd3: lambda: self.byte != 1, 0x8ddd: lambda: self.byte != 64, 0x8de7: lambda: self.byte != 4,
            0x8df1: lambda: self.byte != 7, 0x8dfb: lambda: self.byte != self.settings.external_controller,
            0x8e0e: lambda: self.status & 15 != BASE_CHANNEL,
            0x8f18: lambda: self.byte >= 64, 0x8f5c: lambda: self.compared_part != 0,
        }

    def _message_actions(self):
        return {
            0x853d: lambda: setattr(self, "byte_waits", bool(self.arrivals) and self.arrivals[0][0] <= self.clock),
            0x8ca7: lambda: setattr(self, "byte", self.take_byte()),
            0x8cd0: self.take_status, 0x8d2e: self.choose_parser, 0x8c66: lambda: setattr(self, "parser", self.stack.pop()),
            0x8d48: self.keep_byte, 0x8d99: self.keep_byte, 0x8fb8: self.keep_byte,
            0x8d4d: lambda: self.take_key(LIFT, NOTE_OFF_BYTES), 0x8da4: lambda: self.take_key(LIFT, NOTE_ON_BYTES),
            0x8daf: lambda: self.take_key(PRESS, NOTE_ON_BYTES),
            0x8dd7: self.put(parser=0x8f0a), 0x8de1: self.put(parser=0x8f0e), 0x8deb: self.put(parser=0x8f2e),
            0x8df5: self.put(parser=0x8ef5), 0x8dff: self.put(parser=0x8f32),
            0x8e05: self.put(parser=IGNORED_VALUE), IGNORED_VALUE: self.put(parser=CONTROLLER_BYTES),
            0x8ef7: lambda: self.send(SHOW),
            0x8eeb: self.put(controller="bend"), 0x8ef5: self.put(controller="volume"), 0x8f0a: self.put(controller="wheel"),
            0x8f12: self.put(controller="sustain"), 0x8f2e: self.put(controller="pedal"),
            0x8f32: self.put(controller="external"),
            0x8eef: self.put(parser=BEND_BYTES), 0x8f5a: self.store_controller,
            0x8f4b: self.expect_controller, 0x8f8a: self.compare_leftover, 0x8fd2: self.compare_own,
            0x8f1e: lambda: self.send(LIFT_PEDAL),
            0x8f92: lambda: self.send(PRESSURE), 0x8fbd: lambda: self.send(PRESSURE, self.first_byte),
        }

    def take_status(self):
        self.status = self.byte
        self.channel_part = self.settings.part(self.byte & 15)

    def choose_parser(self):
        self.parser = self.code.word(PARSERS + ((self.status & 0x70) >> 3))

    def keep_byte(self):
        self.first_byte = self.byte

    def send(self, action, key=None):
        self.message = Message(action, self.channel_part, key, self.byte)

    def take_key(self, action, parser):
        self.parser = parser
        self.send(action, self.first_byte)

    def expect_controller(self):
        self.parser = CONTROLLER_BYTES
        self.compare_own()

    def compare_own(self):
        self.compared_part = self.channel_part

    def compare_leftover(self):
        """For the pressure of a channel the OS compares a register which it has not loaded, with the first part."""
        self.compared_part = self.part_in_register

    def store_controller(self):
        if self.controller == "sustain":
            self.sustained[self.channel_part] = self.byte > 0
        else:
            setattr(self.parts[self.channel_part], self.controller, self.byte)

    # ---- the choice of voices for a key which is pressed ----

    def _choice_ways(self):
        searches = (0x7d3f, 0x7d4b, 0x7dbf, 0x7ed2, 0x7ef1, 0x7f16)
        return {address: lambda: self.sought >= len(self.candidates) for address in searches} | {
            0x7bab: lambda: self.main.layer is None, 0x7bb8: lambda: self.main.split is None,
            0x7bc2: lambda: self.main.split_key > self.note.key, 0x7bd2: lambda: self.main.splits_above,
            0x7bd7: lambda: self.main.split_key <= self.note.key, 0x7bdf: lambda: self.main.split_key > self.note.key,
            0x7beb: lambda: self.main.split_layer is None,
            0x7a55: lambda: len(self.keys) < 4, 0x7a61: lambda: self.shifts < 3,
            0x7a80: lambda: len(self.played) == 1,
            0x7ac2: lambda: False not in self.waiting, 0x7acf: lambda: True not in self.waiting,
            0x7d2b: self.is_mono, 0x7d30: lambda: self.mode != MONO,
            0x7d46: lambda: self.modes.reuses_voice,
            0x7d58: lambda: not self.allocator.free, 0x7d99: lambda: not self.allocator.free,
            0x7dc5: lambda: self.voices[self.candidate_voice()].key != self.note.key,
            0x7dcc: lambda: self.allocator.seats[self.candidate_voice()].part != self.note.part,
            0x7dd3: lambda: self.allocator.seats[self.candidate_voice()].is_layer != self.is_layer,
            0x7e14: lambda: self.allocator.seats[self.scanned].zone is not self.zone,
            0x7e18: lambda: self.allocator.seats[self.scanned].is_layer != self.is_layer,
            0x7e1e: lambda: self.scanned in self.allocator.held, 0x7e5a: lambda: self.scanned < 8,
            0x7e64: lambda: not self.allocator.free, 0x7e84: lambda: not self.allocator.lifted,
            0x7c3d: lambda: self.unlinked == 0, 0x7c47: lambda: self.unlinked < self.linked - 1,
            0x7c55: lambda: self.unlinked == self.linked - 1, 0x7c26: lambda: self.tail,
        }

    def _choice_actions(self):
        allocator = self.allocator
        return {
            0x7b90: self.take_note, 0x7a55: self.begin_press, 0x7a61: self.add("shifts"),
            0x7a72: lambda: self.seek(False), 0x7a6c: lambda: self.seek(False), 0x7a8f: lambda: self.seek(True),
            0x7ac8: lambda: self.seek(False), 0x7ad9: lambda: self.seek(True),
            0x7ae0: lambda: list(self.changes),
            0x7d3f: lambda: self.search(allocator.lifted), 0x7d46: self.note_ending, 0x7d4b: self.add("sought"),
            0x7ddc: self.add("sought"),
            0x7d5d: lambda: self.unlink(allocator.free, allocator.held),
            0x7d7d: lambda: self.unlink(allocator.lifted, allocator.held, self.ending),
            0x7d9e: lambda: self.unlink(allocator.free, allocator.held),
            0x7d6b: self.put(called=FROM_ZERO), 0x7d89: self.put(called=KEEPING), 0x7daa: self.put(called=FROM_ZERO),
            0x7e31: self.put(called=KEEPING), 0x7e4c: self.put(called=MOVING), 0x7e76: self.put(called=FROM_ZERO),
            0x7e96: self.put(called=FROM_ZERO), 0x7eb6: self.put(called=FROM_ZERO),
            0x7dba: self.wait_to_steal, 0x7e0e: self.put(scanned=0), 0x7e5a: self.add("scanned"),
            0x7e24: lambda: self.unlink(allocator.lifted, allocator.held, self.scanned),
            0x7e3f: lambda: self.unlink(allocator.held, allocator.held, self.scanned),
            0x7e69: lambda: self.unlink(allocator.free, allocator.held),
            0x7e89: lambda: self.unlink(allocator.lifted, allocator.held),
            0x7ea9: lambda: self.unlink(allocator.held, allocator.held),
            0x7e00: self.begin_note,
            0x85a7: self.put(called=FREEING), 0x7b2b: self.free_voice,
        }

    def is_mono(self):
        return self.modes is not None and self.modes.mono

    def take_note(self):
        self.note = self.tasks[EVENTS].message
        self.main = Modes(self.allocator.program)
        self.zone, self.played = self.allocator.played(self.note.part, self.note.key)
        self.keys = list(self.zone.keys)

    def begin_press(self):
        self.changes = self.allocator.press(self.note.part, self.note.key, self.note.value)
        self.shifts, self.waiting = 0, set()

    def seek(self, is_layer):
        self.is_layer = is_layer
        self.modes = Modes(self.played[is_layer][1]) if is_layer < len(self.played) else None
        self.lift_done = self.modes is None

    def search(self, voices):
        self.candidates, self.sought = list(voices), 0

    def candidate_voice(self):
        return self.candidates[self.sought]

    def note_ending(self):
        self.ending = self.candidate_voice()

    def unlink(self, source, destination, voice=None):
        """Records the places in the lists from which and to which a voice will go. The first is taken by default."""
        voice = source[0] if voice is None else voice
        self.unlinked, self.linked = source.index(voice), len(source)
        self.tail = any(other != voice for other in destination)

    def wait_to_steal(self):
        self.waiting.add(self.is_layer)
        if next(self.changes) is not None:
            raise LookupError("a voice was found where the clock had none")

    def begin_note(self):
        change = next(self.changes)
        self.voice = self.voices[change.voice]
        if isinstance(change, Move):
            self.move(change)
            return
        self.program, self.tuning_key = change.program, change.key
        self.voice.start_key, self.voice.start_velocity = change.key, change.velocity
        self.voice.program = change.program
        self.outbox.extend(self.voice.start(change.program, self.parts[change.part], change.key, change.velocity,
                                            change.from_zero, change.glide_from))

    def move(self, change):
        self.program, self.tuning_key = self.voice.program, change.key
        writes = self.voice.move(change.key, change.velocity, change.pressed)
        self.retuned = bool(writes)
        self.outbox.extend(writes)

    def free_voice(self):
        number, allocator = self.voice.number, self.allocator
        self.unlink(allocator.held if number in allocator.held else allocator.lifted, allocator.free, number)
        self.was_held, self.was_mono = number in allocator.held, allocator.seats[number].is_mono
        allocator.finish(number)

    # ---- a key or the pedal which is lifted, and pressure ----

    def _lift_ways(self):
        return {
            0x7b2b: lambda: not self.was_held, 0x7b4a: lambda: not self.was_mono,
            0x7ae4: lambda: not self.keys, 0x7aef: lambda: self.keys[-1] != self.note.key,
            0x7afe: lambda: self.sought_key < 0 or self.keys[self.sought_key] != self.note.key,
            0x7b02: lambda: self.sought_key + self.shifts != len(self.keys), 0x7b11: lambda: self.sought_key >= 0,
            0x7ec6: self.is_mono, 0x7ecb: lambda: self.mode != MONO,
            0x7eda: lambda: not self.allocator.seats[self.candidate_voice()].is_mono, 0x7ee1: lambda: self.mode != MONO,
            0x7eea: self.was_newest, 0x7ef7: lambda: len(self.keys) <= 1,
            0x7f30: lambda: self.sustained[self.note.part],
            0x7b67: lambda: self.sought >= len(self.pedalled), 0x7b6c: lambda: not self.pedalled[self.sought].sustained,
            0x7b72: lambda: self.pedalled[self.sought].part == self.pedal_part,
            0x7c65: lambda: self.pressing.key is not None,
            0x7c74: lambda: self.voices[self.scanned].part is not self.parts[self.pressing.part],
            0x7c78: lambda: self.pressing.key is None,
            0x7c7b: lambda: self.voices[self.scanned].key == self.pressing.key, 0x7c85: lambda: self.scanned < 8,
        }

    def _lift_actions(self):
        return {
            0x7ae4: self.begin_lift, 0x7afd: lambda: setattr(self, "sought_key", len(self.keys) - 2),
            0x7b02: self.add("shifts"),
            0x7b11: self.add("sought_key", -1),
            0x7b1a: lambda: self.seek(False), 0x7b21: lambda: self.seek(True),
            0x7ed2: lambda: self.search(self.allocator.held), 0x7f16: lambda: self.search(self.allocator.held),
            0x7f1e: lambda: self.unlink(self.allocator.held, self.allocator.lifted, self.candidate_voice()),
            0x7efd: self.move_back, 0x7f34: self.lift_voice,
            0x7ef0: self.pass_over, 0x7f15: self.pass_over, 0x7f49: self.pass_over,
            0x7b62: self.begin_pedal, 0x7b7b: self.release_pedalled, 0x7b8a: self.add("sought"),
            0x7c65: self.begin_pressure, 0x7c72: self.press_part, 0x7c82: self.press_voice, 0x7c85: self.add("scanned"),
        }

    def was_newest(self):
        return not self.keys or self.keys[-1] == self.note.key

    def begin_lift(self):
        self.changes = self.allocator.lift(self.note.part, self.note.key, lambda: self.sustained[self.note.part])
        self.shifts = 0

    def move_back(self):
        self.lift_done, change = True, next(self.changes)
        self.voice, self.called = self.voices[change.voice], MOVING
        self.move(change)

    def lift_voice(self):
        self.lift_done, change = True, next(self.changes)
        assert isinstance(change, Lift)
        voice = self.voice = self.voices[change.voice]
        voice.lift_key()
        if change.clears_pressure:
            voice.pressure = 0
        if change.released:
            voice.release()

    def pass_over(self):
        """A program of the key had no voice to lift."""
        if not self.lift_done:
            self.lift_done = True
            if next(self.changes) is not None:
                raise LookupError("a key was lifted where the clock had none")

    def begin_pedal(self):
        self.pedal_part, self.sought = self.tasks[EVENTS].message.part, 0
        self.pedalled = [Pedalled(voice, self.allocator.seats[voice].part, self.allocator.seats[voice].sustained)
                         for voice in self.allocator.lifted]
        self.allocator.lift_pedal(self.pedal_part)

    def release_pedalled(self):
        self.voice = self.voices[self.pedalled[self.sought].voice]
        self.voice.release()

    def begin_pressure(self):
        self.pressing, self.scanned = self.tasks[EVENTS].message, 0

    def press_part(self):
        self.parts[self.pressing.part].pressure = self.pressing.value

    def press_voice(self):
        self.voices[self.scanned].pressure = self.pressing.value


class Pedalled(NamedTuple):
    voice: int
    part: int
    sustained: bool


def arrivals(messages):
    """When each byte of MIDI has come, as pairs of time and byte. A byte waits for the one before it on the wire."""
    free, arrived = 0, []
    for time, message in messages:
        for value in message:
            free = max(free, round(time * MASTER_CLOCK)) + BYTE_TIME
            arrived.append((free, value))
    return arrived
