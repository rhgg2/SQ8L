# Notes on the hardware oracles

**This is the lab notebook of the hardware engine: how each finding was reached, what failed, and
what is known of the ROM.**

The model itself is in `design/hardware-engine.md`. A finding moves there once it is settled, and its
evidence stays here.

## Tools

| Tool | Use |
|---|---|
| `spice/vcf.py`, `tests/test_circuit.py` | the CEM3379 filter in ngspice |
| `firmware/firmware.py`, `tests/test_firmware.py` | boots OS 1.8 and logs its writes |
| `firmware/rules.py`, `tests/test_rules.py` | the rules of the envelopes and LFOs, confirmed on random programs |
| `firmware/voice.py`, `tests/test_voice.py` | the rules from the modulation sources to the bytes written, confirmed in lockstep with the OS |
| `firmware/notes.py`, `tests/test_voice.py` | the rules which give notes to voices, confirmed in the same run |
| `firmware/clock.py`, `firmware/control.py`, `tests/test_clock.py` | the control half on a clock of its own, whose whole write streams are the OS's |
| `firmware/disassemble.py` | disassembles the ROM, and finds bytes and the uses of an address in it |
| `sound/play.py`, `tests/test_sound.py` | plays the ROM's writes through the reference sound half |
| `sound/compare.py` | the same against the SQ8L engine, with an optional variant of `sound.cpp` |
| `sound/levels.py`, `tests/test_engines.py` | the OS's levels, cutoffs, LFOs and programs against the SQ8L engine's |
| `tests/test_cpu6809.py` | our 6809 against another emulator |

Each file's header has its command. The downloads are in `original/sq80/`, which git ignores: the OS
and wave ROMs, the schematics, the service manual, the CEM3379 data sheet, and MAME's `esq1.cpp` and
`es5503.cpp`. The OS ROMs and documents are from `https://www.buchty.net/ensoniq/`.

## Map of OS 1.8

Addresses are in the fixed upper half of the ROM. `Y` is a voice's record: eight of them, 231 bytes
apart from `$4070`. `firmware.py` can log the writes to a range of memory, with the instruction which made each.

| Address | What is there |
|---|---|
| `$853D`, `$F6F8` | IRQ and FIRQ handlers |
| `$952D` | receives a SysEx message, after its `F0 0F` |
| `$83F3` | switch to the next task; the tasks are cooperative |
| `$86D2` | asks the keyboard processor to calibrate, and waits for a byte of `$C0` or more |
| `$EA4D` | the voice loop, which runs service passes without a timer |
| `$F3FD` | computes one voice, ending in its pitch, first volume step and first pan step |
| `$F1AB` | second volume and pan step of a voice, and its resonance |
| `$F1DE` | one of the four level and filter steps, for all eight voices |
| `$F23B` | the turn: one step of delay or drift for each LFO of one voice, whose number is in `$61` |
| `$F265`, `$F2D6` | start an LFO, and advance it by one pass |
| `$F332`, `$F343`, `$F36B` | a turn with rising depth, with falling depth, and with drift |
| `$E9E9`, `$E9E4` | start a note with its envelopes from 0, and with their values kept unless the ENV flag is set |
| `$F37E` | moves a mono note to another key |
| `$F429`, `$F451`, `$F479` | a pass of a glide up, of one down, and of none; `107,y` points to one |
| `$F38B` | looks up a note's velocity in both tables, and starts its glide |
| `$EB48` | sets the table of the 16 modulation sources, at `$68` in RAM, and a voice's pointers into it |
| `$ECB3`, `$ED0B` | an oscillator's sources and amounts, and its wave and tuning for the key |
| `$F09C` | computes an oscillator's volume and pitch, and writes them |
| `$EFCB` | computes a voice's level code, pan and cutoff |
| `$F66D` | finds a voice's calibration, by making its filter oscillate |
| `$EEEA`, `$EEAA` | start and release a voice's four envelopes |
| `$EF7E` | starts a segment of an envelope |
| `$EDCF`, `$EDEF` | one pass of a rising and of a falling envelope |
| `$FF1D`, `$FB9D`, `$FC9D` | envelope tables: passes for a time, logarithm of a distance, step |
| `$FA1D`, `$FA9D` | tables of 128: linear and steep velocity |
| `$FD9D`, `$FE9D` | tables of noise and of drift, indexed from −128 to 127 |
| `$FF9D` | table of 7: in which of seven passes a slow LFO steps |
| `$F91D` | table of 128: level to DAC code, from 9 to 255 |
| `$F99D` | table of 128: oscillator volume to DOC volume |

The four envelopes of a voice are 18 bytes apart from `Y`. In each, bytes 10 and 11 are the value, 12 and 13
the step, 14 the target, 15 and 16 the passes left, and 26 is T4 with the *R* flag in bit 7. The three LFOs come before `Y`, 14 bytes
apart from `Y` − 112. In each, byte 0 is the phase, 1 the frequency, 5 the depth and 13 the output. The factory
programs are at `$3000` in the low ROM: 40 of 102 bytes, in the format of SysEx without its nybbles.

In RAM, the edit buffer is at `$0D30` and the internal bank at `$1010`, both in the format of the factory
programs. `$E3` is the ENABLE setting of the MIDI page, from 0 for `KEYS` to 4 for `KS+CT+PC+SS+SX`.

The nine parts are at `$02D4`, 27 bytes apart. In each, bytes 0 and 1 point to the program, 4 is the MIDI channel, 6 the
bend, 7 the sustain pedal, 8 the wheel, 9 the pedal, 10 the external controller, 11 the pressure and 12 the volume.
`$0BC6` has a pointer to the part of each MIDI channel, for the modes `MULTI` and `MONO`. `$89E7` fills it.

The settings of the instrument are `$D8` for the tuning, a word in 1/256 semitone, `$DC` for 4 times the bend's range,
and `$DD` for the bend, 0 for `ALL` and 1 for `HELD`. `$DE` is the base channel, `$E0` the number of the external
controller, `$E1` whether pressure is received, and `$E2` the MIDI mode, from 0 for `OMNI` to 3 for `MONO`.

In a voice's record bytes 4 and 5 point to its part, and 6 and 7 to its note in the part. Byte 9 has bit 1 set while the
key is down, bit 2 while the sustain pedal holds the note, and bit 0 in the release. The bend it took is at 92, less 64,
and its key at 97. In a voice's record the pressure is at 99, the calibration at 93, the resonance at 90, and the flag
which keeps the envelopes cycling is bit 7 of 91.

In the low ROM, bank 2 gives notes and pressure to voices: `$7DE4` points a voice to its part, `$7C65` stores a message
of pressure, `$7B2B` frees a voice and clears its pressure, and `$7B62` lifts the sustain pedal. `$7A52` hears a key
pressed and `$7AE1` one lifted. `$7B90` finds the programs which a key plays, `$7D2B` looks for a voice, `$7E0E` does so
for a mono note, and `$7E84` steals one.

The lists of voices are linked through bytes 0 to 3 of their records. The heads and tails of the free, held and lifted
lists are at `$44`, `$48` and `$4C`. The two zones of a part are at its bytes 15 and 21: four keys, their count, and the
last key. In a voice's record bit 7 of byte 9 marks a layer and bit 7 of byte 8 a mono note, and 103 to 106 are the
pitch and step of a glide. `$DF` is a setting which sends notes that find no voice to MIDI instead of stealing.

In the low ROM, bank 1 has the zones of each wave at `$7000`, 16 to a wave and 8 keys to a zone, and the settings of a
zone at `$74B0`. Bank 7 is the table of frequencies.

A write to `$68F8` plus the voice selects none of the DAC's outputs. The OS makes one before and after the others, and
the tests leave them out.

The DAC addresses are `$68F0` filter, `$68E8` resonance, `$68D8` pan and `$68B8` level, plus the voice.
The header comment of MAME's `esq1.cpp` exchanges the last two; its code is right. MAME also labels
the converter's battery input 5, while the OS reads it at 4.

## How the findings were reached

### The CPU clock and the DOC arbiter

Read from the digital schematic. `CPUE` follows the DOC's `CAS`, and `U11A` holds it through a cycle
addressed to the DOC. That `CAS` pulses twice in a slot is inferred, from the 2 MHz grade of the
processor and MAME's clock.

### Loading a program

1. The OS ignores SysEx after our boot, as its ENABLE setting is then 3. `firmware.py` sets it to 4 in memory.
1. A dump of one program then reaches the edit buffer in 65 ms, and the OS shows its WRITE PROGRAM page. The
   bytes are stored as they come: no check of them was seen in the code.
1. MALLET sent so plays a held note with the same values as the MALLET of the ROM. The page and the edited program
   do not slow the passes: over 8 s of BELTOM, MALLET and FLOON, with 0, 1 and 8 notes, the mean length of a pass
   was within 0.001 ms of that for the same program in the bank.
1. Writing a program over the edit buffer in memory has no effect, as the voices go on reading the bank. Writing it
   over a slot of the bank, and selecting that by a program change, does work.
1. In one trial a program change sent 0.5 s after a dump was ignored, and the dumped program played on. A scenario
   which changes program will need the bank.

### The wave ROM bank

The late latch is `U53` on the digital schematic. The OS writes bit 7 of each control register to suit
the next slot. Which of the two bank bits is the higher was settled by the one-shot waves: with the
right order, nearly all of them end in a zero byte at the end of their table.

### The amplifier's curve

1. The literal reading of the data sheet gives about −20 dB at 0.2 V, and held quiet releases up.
1. SQ8L's `kAmpShape` cannot be applied to DAC codes, since its index is the level before the table at
   `$F91D`. Used on codes, it made the decays much too fast.
1. Every second entry of `kAmpShape` against the table at `$F91D` gives gain against voltage. This is
   a line, to a correlation of 0.9995. Its threshold of 0.22 V is from a least squares fit in decibels.
1. The slope below the threshold, 80 dB in 0.2 V, is the data sheet's. With it the gain is about
   −100 dB at 85 mV, which the data sheet gives as the voltage of least gain.
1. The other sheets found do not settle the gain at 0.2 V. The CEM3389's repeats the CEM3379's sentence, and so
   does Alfa's for its AS3372E, with 100 mV for 200 mV. None has a graph.
1. A line to 0 dB at 5 V which joins smoothly to the exponential would meet it near −47 dB. A join at −20 dB
   is a sharp corner, where the data sheet has a "slight rounded knee".

### The envelopes and levels

1. SQ8L converts the 40 programs in the ROM to exactly its own, with 12 of 63 taken from the final level.
1. SQ8L's envelopes have the ROM's rule and table of times, but they divide exactly to find a step.
1. SQ8L's levels are the ROM's scaled by its final level, to within 3 of 255, in the six programs tested.
1. The 12 does not explain the releases of FLOON and MALLET. With SQ8L given the full final level, or the ROM
   the reduced one, no fall changed by more than 5 dB, and neither gap closed.
1. SQ8L's cutoffs are the ROM's to within 3 of 255 in BELTOM, MALLET, HAUNT and TOMTWO, whose envelopes move them.

### The endings of FLOON and MALLET

1. FLOON's sound varies by several decibels from one tenth of a second to the next in both engines, as two of its
   oscillators beat. The difference first seen, 19 dB against 32 dB, was between two windows of 50 ms.
1. `sound/compare.py` now plays a note twice, released and held, and compares the two. They are identical up to the
   release, so most of the beating cancels. This works only where a performance can be repeated exactly.
1. By that measure the release takes 31 dB from FLOON in 0.8 s in the reference, and 33 dB in SQ8L. Its filter is
   fully open throughout.
1. MALLET's filter does not close. The release takes its cutoff from 97 up to 146, and SQ8L's from 99 to 146.
1. MALLET differs while held. After its first moments the sound is mostly its first oscillator, whose volume falls
   with an envelope. The OS's volumes for it are SQ8L's to within a few steps, but the curves which follow differ.
   At DOC volumes of 28 and 23 the Apple IIgs curve gives −37 and −53 dB, and SQ8L's −30 and −37 dB.
1. Giving `sound.cpp` SQ8L's curve settled it. Entry 2*n* of `kDocLevelTable`, divided by entry 254, was used at the
   DOC volume which the table at `$F99D` has for *n*. The held note then fell 21.4 dB in place of 26.3, against 20.8
   in SQ8L, and the released note kept within about 1 dB of SQ8L's for 1.4 s.
1. In MALLET the OS puts oscillators 1, 2 and 3 of the program in the second, third and first slots of the voice.
   Volumes must be paired so when they are compared with SQ8L's.

### The rules of the envelopes and LFOs

1. The rules were read from the code, and then tried on programs made at random. This found two things missed in
   reading: a distance over 127 is a negative index into the table at `$FB9D`, and a step of 128 or more overflows.
1. A note can start between the last voice of a pass and the turn, 1.7 ms later. Its LFOs then take that turn. It can
   also start after the turn, before the first voice of the next pass. The tests thus read the turns from the log.
1. While the OS waits after booting, nothing in the voices' records changes. Scenarios started at a round after
   waits of 0.5 s to 0.71 s gave the same writes in the same order, with times within 0.24 ms.

### The rules of modulation

1. The test runs the rules in lockstep with the OS. The log gives the schedule, and the program, settings, notes and
   controllers give the values. Over 300 random programs, 19.8 million writes were the ones predicted, in the same order.
   Two of 240 programs run later differed in the wave table or size of an oscillator with a low key, which had not been
   compared before. The ROM's sums there have 8 bits, and lose their carry.
1. A controller can change while a voice is computed, after some of its parameters have been found. The writes of that
   voice are left out for four passes, as the change can go from LFO to LFO through their depths. This was 7% of them.
   With two passes, 3 cutoffs in 200 programs were off by one for this reason.
1. Half of the programs were played in `MULTI`, on nine channels with a part each, and half in `OMNI`. The tuning, the
   range of the bend and `HELD` were random, and half of the notes were held by the sustain pedal after their keys.
1. The settings are put in memory before a scenario, and so are the channels' parts. The panel was not used.
1. That a voice's pressure is cleared as it is freed was missed in reading, and found by the test.
1. The log gives an interrupt's writes to the stack the address of the instruction before it. A mark taken from the log
   thus needs the address written as well as the instruction.
1. A sum of pitches below −32768 wraps to a high pitch. A pitch in the lowest 1/16 semitone reads the registers of the
   floppy controller, which come before the table of frequencies. They are 0 in the oracle.
1. Not confirmed: a calibration other than 0.

### The rules of notes

1. The rules were read from the code, and the test then ran them over 400 random scenarios, half of them with every flag,
   layers, splits and the MIDI modes `OMNI`, `MULTI` and `MONO`. All 28 million writes compared were those predicted, and
   so was the voice of each of more than 10,000 notes.
1. The runs found one thing missed in reading: when a note must steal and its layer need not, the layer starts first.
1. The OS can read the pedal within 10 µs of its interrupt. The test takes the pedal from the branch the OS took, and
   fails if that disagrees with a pedal which has stood still for 1 ms.
1. A free voice in the mode `MONO` glides from wherever its last note left it, which may have been in another part.
1. The delays are over 24 random programs, for eight single notes and one chord of eight in each. The interval between
   two notes of a chord was 3.94 to 4.44 ms, and the spread of the eight 27.7 to 30.4 ms.
1. None of the OS's 40 programs has a layer, a split or the MONO flag, and only MINI M has a glide.
1. Not run: notes sent on to MIDI for want of a voice, the local keyboard, and programs of the cartridge.

### Notes in SQ8L

This is from reading the port's `Master.cpp`, and was not measured.

1. With the VC flag clear SQ8L takes a free voice for a repeated key every time, while the OS lets a key have two lifted
   voices and then takes the older again.
1. SQ8L steals the released voice whose note started first, and the OS the one whose key went up first.
1. A stolen voice in SQ8L goes on in a slot of its own while it fades out over 5 ms, unless the program asks for hard
   stealing. The OS cuts it off.
1. SQ8L has no layers or splits. Its converter does not read their four bytes, and writes them as 0.
1. SQ8L starts the notes of a chord together.

### The length of a pass

1. Over ten random programs the mean pass was 11.93 ms with no notes, 11.96 to 12.01 ms with one, and 12.20 to 12.58 ms
   with eight.
1. The computing of the voices took 8.26 ms of it with no notes, 8.29 to 8.34 ms with one and 8.58 to 8.78 ms with
   eight. The rest was 3.66 to 3.72 ms throughout. Interrupts are included in both.
1. Every instruction was then traced over 24 random scenarios. The voice loop took 84% of the cycles, interrupts 14%, notes and
   other events 1.6%, and the task which follows controllers 0.1%. In idling only the loop and the timer's interrupt run.
1. The timer's interrupt takes 256, 266 or 278 cycles, or 128 to 139 µs. The difference is a countdown of five of its ticks, which
   the loop sets twice a pass. The OS waits for it to end before the next half of a pass, which is always longer.
1. The work of a voice's three oscillators took from 768 to 1011 cycles, mostly by the signs of their sources and amounts.
1. A controller was stored between 0.06 and 0.19 ms after the last byte of its message, and mostly at 0.07 ms. Channel
   pressure reached the voices after 0.5 to 2.2 ms.

### The clock

1. The clock and the OS were compared by their paths, instruction by instruction, and then by their writes. In 300 random
   scenarios of 7 s, every write was equal in address, byte and time. Some of them lifted keys by a velocity of 0, and some
   set no controllers.
1. This found that the OS boots each part with a volume of 126. The lockstep tests had always set a volume first.
1. It found the second reading of a source, whose sign the OS corrects for after it multiplies. With 80 controllers in a scenario,
   one changed between the two readings in 2 of the first 14.
1. The settings used to be applied before the start of a scenario. They changed the passes up to it, and so moved the start
   against the timer. They are now applied at the start.
1. For the pressure of a channel the OS compares the register X with its first part, at `$8F5E`, without having loaded it. Whether it
   tells the task for controllers thus depends on what was interrupted. `control.py` follows the part in X for this.
1. The task for the display also loads a part into X, at `$7125` after a message of volume. This was missed at first, and 2 of 24
   scenarios with more controllers then differed. `tests/test_clock.py` now sends runs of pressures after volumes to meet it.
1. The code at `$8DD3` tries a controller's number against 1, 64, 4 and 7, and then against `$E0`. Any other goes to `$8E05`,
   where 6 and 96 to 101 edit the program on the panel. This needs the base channel, `$E3` = 4 and `$A8` = 1. In a scenario
   `$A8` is 14, as the OS shows its WRITE PROGRAM page, so that these are ignored too.
1. This was then confirmed in 300 scenarios, with random numbers for the external controller and 40 further controllers
   in each. All 30 million writes were equal, and 7698 of the controllers were ignored.
1. In the mode `MONO` the channel below the base channel is a global one. A controller there is stored in the parts of all the
   tracks, at `$8F74`. Its number is in `$23`, which `$8A2F` sets. This was read in the code, and is not modelled.
1. A key of which one is held in its zone, and which is not that one, makes the OS look at the byte before the zone's keys. If that
   byte is the same key, the OS drops the key which is held. This was read in the code at `$7AFE`, and is not modelled.
1. Not covered: the MIDI mode `POLY`, editing by MIDI, program changes, and SysEx. The clock stops with an error at a branch that it does not know.

### The LFOs of SQ8L

1. SQ8L's rule for the phase, its waveforms and its tables of noise and drift are the ROM's.
1. Its passes have a fixed rate of 83.59 Hz. Its output comes one pass later, and is rounded up where negative, so
   that it is 1 higher in most of those passes.
1. It steps the depth and the drift every 8⅛ passes from the start of the note, where the ROM waits for a turn.
1. It has no drift at frequencies below 7. With a delay of 0 it drifts where the ROM does not.

### Velocity

1. SQ8L's two tables of velocity are the ROM's. It also puts the source VEL through the linear one, while the ROM
   uses the velocity itself.
1. The table takes 3 from a velocity of 80, and 7 from 100 and 112. SQ-BRS's cutoff in SQ8L is lower by just these
   amounts throughout a note.
1. SQ8L loses the bit which selects the steep table when it converts a program of the SQ-80. Five of the 40 factory
   programs have it set in some envelope: MALLET, FRTBAS, SQ-STR, ANAREV and HAMDUL.
1. The second envelope of MALLET has it, and sets the volume of the third oscillator. With the bit cleared in the
   program which the OS plays, the difference in volume falls from between 11 and 18 of 127 to under 5. Most of
   the rest is the step of the envelope, which the ROM's table has as 0.79 a pass and exact division as 0.82.
1. The bit cannot be restored in SQ8L's program, by adding 64 to its LV. SQ8L's arithmetic for the steep table is
   not the ROM's, and the oscillator then starts at a volume of 23 in place of 124.

### Modulation in SQ8L

1. With sources which stand still, SQ8L has the ROM's pitches and volumes exactly, in 100 random programs. Its cutoffs
   and pans are 1 higher in some, as it rounds a negative sum up.
1. At the extremes of pitch the two differ, as SQ8L's sums do not wrap. The bend was within 4 cents.
1. The OS takes the pedal from controller 4. SQ8L's converted programs take it from controller 36.
1. The OS takes the source PRESS from the pressure of the channel as well as of the key. SQ8L takes only the key's.
1. SQ8L converts its factory bank by a routine of its own, which drops the sign of the amounts for the filter and pan.
   This affects HAUNT, TOMTWO, FLOON, HUSH, CLIOPE, EL-GTR, ANAREV and ELDRM3. In most it takes a wheel or pressure to
   hear it, but TOMTWO's pan has 120 in place of −8 for its second LFO, and ELDRM3's 65 in place of −63 for its first
   envelope. Its code for a SysEx dump keeps the sign.

### Comparisons with SQ8L

The two engines must start the phrase at the same instant. The first files compared, in
`oracle/out/first-sound/`, have SQ8L 50 ms late, and decays measured from them against `play.py` were
wrong by up to 11 dB. The attack must also be left out when octaves are compared, as it masks the
differences in the held sound.

## What rests on SQ8L

Agreement with SQ8L is no evidence for these, as they were fitted to it:

- the threshold of the amplifier, 0.22 V, and with it the gain of −56 dB at 0.2 V;
- the compression of the filter's cutoff at the top of its range.

## Dead ends

- An ngspice `pulse(...)` source with no period stays on for the whole run, and puts DC on the filter's
  input. `spice/vcf.py` uses `pwl`.
- MAME's filter is no reference for cutoff: it is about 8 times too low.
- The data sheet's distortion figure does not fix the scale of the tanh. It omits the test frequency,
  which leaves a range of about 2.5 in drive.
- With linear feedback, the netlist's pitch of oscillation sags to 0.6 of the cutoff at 5 V of
  resonance. A limit of 25 to 50 mV keeps it within 10%. The renderer has 50 mV, and `spice/vcf.lib`
  is still linear.

## Leads

- Rainer Buchty's *Inside SQ80*, at
  `https://www.deepsonic.ch/deep/docs_manuals/ensoniq_sq-80_technical_description.pdf`, lists hidden functions
  on RECORD with another key: FILTER recalibrates the filters, and COMPARE is an "Analog Voltage Check".
- A recording of a note dying away on an SQ-80 would show the amplifier's gain at 0.2 V: does it fade into the
  noise, or stop at about −30 dB?
- The calibration routine at `$F66D` sets the resonance to 255 and moves the cutoff until four cycles of the filter take
  29 to 32 rounds of a loop of 34 µs. With 8.5 µs more for each cycle this is 3.6 to 3.9 kHz. It keeps the code reached
  less 144, or 0 if that is negative. Our cutoff law, fitted to SQ8L at the top, gives 3.74 kHz at 144. The count was
  made by hand, and the routine has not been run.
- Chris Hülsbeck's recording of an SQ-80 against SQ8L, `files/sq8l/SQ80vsSQ8L.mp3` on Buchty's site.
  Nobody has analysed it.
- Upstream issue 41 has Rainer Buchty's reading of the OS listing. It mentions Ole on KvR, who probably
  still has an SQ-80, and someone with an ESQ-1. Its rate of 42 Hz for filter targets is not what the
  ROM does: they are refreshed at every pass.
- The fork `Poonna/SQ8L-X` has a nonlinear CEM3379 filter, with a calibration stated to be a guess.
- `mo0kid/wave` has a CEM3387 model with an ngspice comparison, `docs/cem3387-filter.md`. It is GPL-3,
  so we take ideas from it and no code.
