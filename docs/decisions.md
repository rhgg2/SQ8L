# Decisions

**This is the dated log of design decisions, newest first.**

- **2026-12-31** — The host translates MIDI on its way in, so that the control half hears only what
  a real SQ-80 could be sent, and can still be checked against the OS. It renumbers up to three
  controllers which an SQ8L program names, as the wheel, the pedal and the external controller, and
  a fourth reads as 0. A part which held every controller would lose no modulation, but its programs
  could not be checked against the OS. All Notes Off, which the OS ignores, becomes a note-off for
  each key which is down and a lifted sustain pedal. Ignoring it could leave notes hanging, and
  cutting the voices as SQ8L does would need an input which the ROM lacks.

- **2026-12-31** — The clock of the control half is exact, so that conforming to the OS means
  equality of the whole write stream, with no tolerance. A clock some microseconds out lets a note
  or controller fall on the other side of a voice's computation, and a stream which differed would
  then not show whether a rule or the clock was wrong. The clock walks the ROM's instructions and
  the rules say which way each branch goes, so that only the clock has the shape of the ROM. An
  oddity of the ROM which shapes the sound of a program is kept, since programs were made by ear
  with it. A clear bug is not reproduced, and is listed in the design as an exception. Accidents
  which cannot be heard are reproduced in the oracle's version, to keep its tests exact, and left
  out of the plugin's.

- **2026-12-30** — The control half gives notes to voices as the OS does, layers, splits and the
  MIDI mode MONO included, while what the plugin offers of these is left to phase 3. The picture of
  the firmware then holds for any program without an exception, and layers bear on which voice is
  stolen, so that they are easier to include now than to add. SQ8L has neither layers nor splits,
  and offering them would take work on the editor. If the plugin never does, some of this code will
  serve only the tests, and can go. The other programs of such a scenario are written into the bank
  in memory, so that it cannot be sent to a real SQ-80 as one dump.

- **2026-12-30** — The control half has parts, as the ROM does. A part holds the bend, wheel, pedal,
  external controller, pressure and volume, and a voice is given one as its note starts. The host
  chooses how many there are: one by default, or one for each MIDI channel, so that each channel can
  bend its notes and modulate its filter independently. With a single set of controllers this would
  later have meant changing what a voice reads. With every controller copied to the voices, the
  structure would no longer be the ROM's. Parts can be confirmed against the OS in its MULTI mode.

- **2026-12-30** — Eight of the SQ-80's factory programs have negative amounts for the filter or pan
  which the original SQ8L made positive. Corrected copies follow the original 40 in bank D, and the
  40 are unchanged, so that existing sounds stay as they were. The plugin's shared library adds
  them, and a library made without that call is still the original's to the byte.

- **2026-12-30** — The control half reproduces the timing of the ROM, by a clock which counts the
  cycles of the firmware's work. The length of a pass depends on the program and the number of
  voices, and the speed of the envelopes and LFOs follows it. The effect is small, but it is part of
  the character of the instrument. The effect of starting notes is not small: a chord of eight holds
  up every other voice for about 30 ms, and its own notes start 4 ms apart. The rules are tested in lockstep, on the schedule read from the
  ROM's log, and the clock is tested apart from them. A clock 0.1% out slips by more than half a
  pass in 8 s, so that a stream which failed to match would otherwise not show whether a rule or the
  clock was wrong.

- **2026-12-30** — A scenario starts at the beginning of a round of eight service passes, on a
  freshly booted machine. The place in the round decides when the delay of an LFO first steps, and
  it is the only state which changes while the OS waits. The control half can thus start from one
  fixed state, as can an instance of the plugin, and nothing in the ROM's memory is altered. Other
  phases of the LFOs are reached by the notes of the scenario itself.

- **2026-12-30** — The program of a scenario reaches the OS as a SysEx dump to its edit buffer.
  Writing it into a slot of the internal bank in memory plays the same notes, but the dump could
  also be sent to a real SQ-80. The cost is that a scenario has one program.

- **2026-12-30** — The release of a note is compared between the engines by playing it twice,
  released and held, and taking the difference in level. The two are identical up to the release, so
  most of the beating between oscillators cancels. This needs a performance which repeats exactly,
  so recordings of a real SQ-80 will need another measure. A constant of the sound half is not
  adjusted to SQ8L to close a difference found this way, since SQ8L would then be its only evidence.

- **2026-12-30** — The rules of the control half are read from the code of the OS ROM and stated in
  the design doc in our own terms, and the control half is written from those statements. Each rule
  is confirmed by predicting, pass by pass, the values the ROM holds in memory. The write stream
  alone shows only the end of a chain of envelope, velocity and modulation, and a rule fitted to it
  could hold by coincidence.

- **2026-12-30** — The firmware oracle runs the OS ROM on a 6809 of our own, in place of MAME: the
  times of its writes need the order of bus cycles within an instruction, and the board's stretching
  of cycles addressed to the DOC, which MAME's SQ-80 leaves out. MAME also needs the wave ROMs.
- **2026-12-30** — The hardware engine is a second engine beside the SQ8L engine, split at the bytes
  the SQ-80 firmware writes to the DOC and the CV DAC. Its control half is our own code, tested
  against the OS ROM running in an emulator; its analog half is tested against a SPICE netlist. It
  is developed independently of upstream, with a later merge in view.
