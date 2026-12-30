# The hardware engine — an SQ-80 split where the SQ-80 splits

> opened: 2026-12-30 · status: sketch

**The hardware engine models the SQ-80 as two halves joined by the bytes its firmware writes: a control half that produces the same writes as the real OS, and a sound half that turns those writes into audio as the DOC and the analog board do.**

## The write stream

1. The engine is two halves whose only connection is a timed sequence of byte writes. The **control half** receives MIDI and a program, and emits the sequence. The **sound half** receives the sequence, and emits audio.

1. A **write** is an address, a byte and a time. The address is either a register of the DOC — the ES5503 oscillator chip — or one of the 32 outputs of the CV DAC, which are four per voice: filter frequency, resonance, level and pan.

1. The time of a write is the end of its bus cycle, counted in cycles of the 8 MHz master clock, from which the DOC is also clocked.

1. A cycle of the firmware's processor lasts four master clocks. The board stretches a cycle addressed to the DOC, where necessary, so that it ends on a multiple of eight. Thus DOC writes fall on a grid of 1 µs, and DAC writes on one of 0.5 µs.

1. In play the firmware reads back only the volume and control registers of the DOC, whose values it wrote itself. The write stream thus needs no return path.

1. A **write stream** is a sequence of writes in order of time. It can be recorded to a file and played into the sound half without the control half present.

## The firmware oracle

1. The **firmware oracle** is the SQ-80 OS 1.8 ROM running in an emulated 6809, with every write to the DOC and the CV DAC logged. It extends the method of `oracle/`, which runs the original plugin in the same way, to the original instrument.

1. The 6809 is our own, in `oracle/firmware/`. It performs each bus cycle of an instruction in order, since the time of a write depends on its place within the instruction. It is tested against an independent emulator, and against the cycle counts of the data sheet.

1. Around it are the memory, the serial chip with its timer, and the converter which reads the wheels, sliders and battery. The keyboard processor is reduced to the one reply for which the OS waits as it boots, and the floppy controller to a constant status.

1. A **scenario** is a program, a script of timed MIDI events, a duration and the settings of the instrument, which are defined under Parts. The **reference stream** of a scenario is the write stream which the firmware oracle logs for it.

1. The program of a scenario is sent to the OS as a SysEx dump of a single program, with the OS set to admit SysEx. It arrives in the edit buffer, and the notes which follow play it. A scenario whose program has a layer or a split also has the other programs which these play, and they are written into the OS's bank in memory.

1. A scenario starts with the first round of service passes to begin at least 0.5 s after its program is sent. A round is defined in the next section. The times of the scenario's MIDI events, and of the writes in its reference stream, are counted from there.

1. The machine is freshly booted for each scenario, its LFOs stand still until a voice has played, and the settings are applied at the start. The start of a scenario is thus always the same, to the cycle.

1. The ROM is supplied by the developer, as `SQ8L.dll` is for the existing tests. The repository holds hashes of reference streams.

## The control half

1. The control half is new code whose write stream conforms to the reference stream in every scenario.

1. A **service pass** is one round of the firmware's work on all eight voices, sounding or not. In it each voice's modulations are computed once, and the resulting bytes are written.

1. Passes follow one another without a timer, so that their length is the time which the work takes. A pass lasts 12.0 ms with no voice sounding and 12.8 ms with eight, for the OS's first program. This is a rate of 83.4 Hz falling to 77.9 Hz.

1. The even voices are computed in the first half of a pass, and the odd voices in the second.

1. The last work of a pass is a **turn**, which is given to one voice. The voices take turns in order, and a **round** is the eight passes from the turn of the first voice to that of the eighth. It lasts 96 ms.

1. A voice's bytes are written at different rates:
   - *pitch*: once a pass, when the voice is computed;
   - *oscillator volume* and *pan*: twice, first the mean of the old and new values, and then the new value half a pass later;
   - *resonance*: once, with the second write of the volumes;
   - *filter frequency* and *level*: four times, in equal steps from the old value to the new, for all eight voices together.

1. A write stream **conforms** to a reference stream when the two are equal: the same bytes to the same addresses in the same order, each at the same cycle. The writes to the DAC with none of its outputs selected are left out.

1. An oddity of the ROM is kept if it shapes the sound of a program, as programs were made by ear on machines which had it. The overflow of a large envelope step and the wrapping of a pitch sum are kept for this reason.

1. A clear bug of the ROM is not reproduced, and a scenario which meets one is an exception to conforming. There is one so far: when a key is lifted which is not the one key held in its zone, the ROM can forget the held key.

1. Two further accidents of the ROM are reproduced in the oracle's version of the control half, so that its tests can demand equality, and are left out of the plugin's. They are the second reading of a source, defined below, and a comparison with a register that was never loaded, which changes only the time taken by a message of channel pressure.

1. The control half has a **clock**, which counts the cycles that the firmware's work takes. The length of a pass thus depends on the program and the number of voices, as it does in the ROM, and with it the speed of the envelopes and LFOs. An extension takes no cycles.

1. The clock goes along the instructions of the ROM without their data. At each branch the rules say which way the ROM goes, and the cycles of the path are added up. The rules stay in our own terms, and only the clock has the shape of the ROM.

1. Three things take time in play: the voice loop, the choosing and starting of notes, and interrupts. A timer interrupts once a millisecond, and takes 128 to 139 µs. Each byte of MIDI interrupts as its last bit arrives. An interrupt waits for the end of an instruction, and for the short stretches in which the ROM holds interrupts off.

1. The control half receives MIDI as bytes, each with the time at which it has arrived. A byte takes 320 µs on the wire.

1. An interrupt stores a controller at once, even in the middle of computing a voice. Each modulation thus reads its source at its own time. A source which is not negative is read a second time if its amount is negative, and the two readings can differ.

1. The **schedule** of a scenario is the order in which the ROM computes its voices, takes its turns and receives its events. The rules are tested on the schedule of the ROM, and the clock by whole write streams, for which the control half finds the schedule itself. A failure to conform can then be traced to one or the other.

1. All arithmetic is in integers of the firmware's widths. The firmware's own tables, such as the 128-entry tables at `$F99D` for oscillator volume and at `$F91D` for level, give the values written.

1. The rules of the control half are read from the code of the ROM, and stated here in our own terms. The control half is written from these statements.

1. A rule is **confirmed** when it predicts, pass by pass, the values which the ROM holds in memory or writes as it runs. The rules of the envelopes and LFOs below are confirmed, and so are those of the next three sections.

1. The value of an envelope has 8 fractional bits. It moves in **segments**, each a straight line to a target in a number of passes, which a table at `$FF1D` gives for each time setting from 0 to 63.

1. The step of a segment comes from two further tables, which approximate the division of the distance by the number of passes. The value is held at the target if it arrives early, and set to it in the last pass. The step is a signed number of 16 bits, so that one of 128 or more has the wrong sign. It then usually overflows, on which the value goes straight to the target.

1. The velocity of a note enters an envelope through one of two tables of 128 entries, the **linear** one at `$FA1D` and the **steep** one at `$FA9D`. The lowest bit of the envelope's velocity byte *B* selects the steep table.

1. The three levels of an envelope are scaled as the note starts. With *V* the table's entry for the velocity, and *D* the byte *B* without its lowest bit, the scale is 255 − *B* + *DV*/128, in units of 1/256.

1. As a note starts, its envelopes start from 0 or from the values they have, as the section on notes says. Each then goes through three segments, to the scaled levels L1, L2 and L3 in the times T1, T2 and T3, and holds the last.

1. With the CYCLE flag an envelope holds nothing: its release follows its third segment, unless that ended at 0. The release of the note then has no effect.

1. The times are shortened as the note starts. T1 loses T1V × *V*/128, with *V* always from the linear table. T2 and T3 lose TK × (key − 36)/128 for keys above 36.

1. A release is one segment to 0 in the time T4. With the *R* flag it is two: the first goes in the time T4 to half of the envelope's level less 12, and the second to 0 in the time of setting 39, which is 128 passes.

1. Each voice has three LFOs of its own. An LFO advances once a pass, when its voice is computed, whether or not the voice sounds. It advances once more as a note starts.

1. The **phase** of an LFO has 256 steps in a cycle. At a frequency setting *F* of 7 or more it advances by *F* − 6 in each pass. Below 7 it advances by one step in *F* of every seven passes, which a table at `$FF9D` selects.

1. The four waveforms are functions of the phase. The triangle and saw run from −128 to 127, the square takes the values 127 and 0, and the noise is a fixed table of 256 entries at `$FD9D`.

1. The **depth** of an LFO goes from 2 × L1 to 2 × L2, by the delay setting at each turn of its voice. The first step thus comes up to 96 ms after the note starts.

1. The output of an LFO is its waveform multiplied by the sum of the depth and the depth's modulation source, divided by 256 and rounded down. A negative source counts as 0.

1. **Drift** is a slow wandering of an LFO's frequency, which the HUMAN flag enables. Once the depth has arrived at 2 × L2, each turn adds to the frequency the next entry of a table at `$FE9D`, which is −1, 0 or 1. A delay of 0 with L1 below L2 never arrives, so that there is then no drift.

1. The phase and the place in the table of drift survive from one note of a voice to the next. The frequency and depth are set anew by each note, and the RESET flag sets the phase to 0.

1. Velocity as a modulation source is the velocity of the note itself, unchanged. The source VEL-X is its entry in the steep table.

1. A note ends when its fourth envelope arrives at 0, either by its release or in its third segment. Its resonance and the modulation of its pan are then 0, its oscillators are halted, and its voice is free.

## Parts

1. The state which shapes a performance is held at three levels: the instrument, the part and the voice.

1. The **settings of the instrument** apply to every voice. They are the master tuning, the range of the bend, whether the bend is `ALL` or `HELD`, and the number of the external controller. The tuning is up to a semitone either way, in steps of 1/32 semitone.

1. A **part** is a set of six controllers: the bend, the wheel, the pedal, the external controller, the pressure and the volume. The wheel is controller 1, the pedal 4 and the volume 7. The external controller is 2 when the OS boots. If it is given the number of another of these, or that of the sustain pedal, 64, it never moves.

1. Every other controller is ignored, though its bytes take time to receive. An SQ-80 can edit the program on its panel by the controllers 6 and 96 to 101, and this is left out.

1. The host **translates** MIDI on its way in, so that the control half hears only what a real SQ-80 could be sent:
   - A program of SQ8L can name any controller as a source of modulation. The host renumbers those which the program names, up to three, as the wheel, the pedal and the external controller. A fourth reads as 0.
   - The OS ignores the message All Notes Off, which is controller 123. The host sends a note-off for each key which is down, and lifts the sustain pedal. The notes then end by their own releases.

1. As a note starts, its voice is given a part and a program. The voice belongs to that part until its next note, and takes the values of the part's controllers each time it is computed. Voices of different parts can thus have different modulation of the same program.

1. The SQ-80 has nine parts: one for its base MIDI channel, and one for each track of the sequencer. Its MIDI mode decides which parts are played by MIDI:
   - in `OMNI` and `POLY`, the first part alone;
   - in `MULTI`, the first part and those of the tracks, each on its own channel;
   - in `MONO`, the parts of the tracks on eight consecutive channels, each playing one note at a time in each zone.

1. The control half has as many parts as its host asks for: one by default, or one for each MIDI channel. The second gives each channel its own bend and its own modulation of the filter, as `MULTI` and `MONO` do.

1. A voice has a pressure of its own. It is that of the part as the note starts. A message of channel pressure then sets it in all voices of the part, and one of key pressure in those of the part which play the key. It returns to 0 as the note ends.

1. With the setting `HELD`, only a voice whose key is down follows the bend of its part. Once the key is up, the voice keeps the last bend it took, even while the sustain pedal holds its note. A change to the tuning or to the range still reaches it.

## Notes

1. A note plays one program or two. The second is the **layer**, which a flag of the first program calls for by its number in the bank. The two notes of a layered key have a voice each, and share a part.

1. A program can have a **split** at a key, with a second program for the keys on one side of it, from the split key up or below it. That program can have a layer of its own. The flags of the second program and of the layers for layers and splits are ignored.

1. Each side of the split of a part is a **zone**. A zone remembers its last key, and the keys held in it, up to four. A fifth key held drops the oldest.

1. A voice is **free**, **held** while its key is down, or **lifted** from then until its note ends. A lifted voice is in its release, or waits for the sustain pedal to come up. The voices of each kind are kept in the order in which they became so, and the first is taken first.

1. A key which is pressed takes a free voice. If the same key of the same part has a lifted voice, that voice is taken instead in any of three cases:
   - the program's VC flag is set;
   - the key has a second lifted voice, in which case the older is taken;
   - no voice is free.

1. If no voice is found so, one is **stolen**: the first of the lifted voices, or if there are none, the first of the held. Both programs of a layered key look for a voice before either steals one.

1. A voice taken for the same key keeps the values of its envelopes, unless the ENV flag sets them to 0. A free or stolen voice starts them from 0. The LFOs start in every case.

1. A main note and a layer are told apart when a voice is looked for by its key. A layer which the pedal releases counts as a main note from then on.

1. A **mono** note is one whose program has the MONO flag, or any note in the MIDI mode `MONO`. A zone has one voice for its mono notes, and another for those of its layer:
   - if that voice is held, the note **moves**: it changes its key and velocity and goes on, without restarting its envelopes, LFOs or oscillators;
   - if it is lifted, it is taken as for the same key above;
   - if there is none, a free voice is taken, or one is stolen.

1. When the newest key of a zone goes up while others are held, a mono note moves back to the newest of those, with its velocity unchanged. When another goes up, nothing is heard. In the MIDI mode `MONO` a note does not move back: it is released when its own key goes up.

1. The end of a mono note empties its zone of held keys. A note which steals the voice of a mono note does the same when it ends.

1. In a **glide** the pitch of a voice goes in a straight line to the key of its note. Its step comes from the program's GLIDE time by the tables of the envelopes. The key as a modulation source, and the keyboard tracking of the filter, follow the glide. The scaled key, source 10, does not.

1. A glide starts from a place which depends on how the note came to its voice:

   | Note | Starts from |
   |---|---|
   | which moves | the pitch the voice has |
   | started with the MONO flag | its own key, so that there is no glide |
   | started in the mode `MONO`, on a stolen voice | the last key of the zone |
   | started in the mode `MONO`, on any other | the pitch the voice has |
   | any other, on a stolen voice | its own key, so that there is no glide |
   | any other | the last key of the zone |

1. As a note starts, the OS writes for each oscillator its wave table, the bank bit in the control register of the slot before, its table size, and its control register. It computes the voice, and then sets the oscillators running. The first is given the mode of sync and AM, if the program has either flag.

1. An oscillator is halted and returned to the start of its wave as a note starts if the OSC flag is set, or if its wave is one of the one-shots, from number 54 up. A one-shot also does this to the oscillators after it in the program. The others go on from their phase.

1. A note which moves is given waves for its new key only if that is above the pitch the voice has.

1. The level and cutoff are written last. On a voice which was sounding, the new waves, pitches and volumes are thus heard for up to 2.5 ms with the old level and cutoff, and then these jump. The OS does nothing to soften this.

1. The start of a note takes 3.5 to 4 ms of the processor's time, during which no other voice is computed. The notes of a chord thus start one after another, some 4.1 ms apart, and the last of eight comes 29 ms after the first. The envelopes and LFOs of the voices already sounding stand still meanwhile.

1. The delay of a single note, from the end of its MIDI message to its level, is 4.2 to 6.1 ms. In this 0.5 to 2.4 ms go on receiving the message and waiting for the voice loop to pause, 0.3 ms on finding a voice, and the rest on starting it.

## Modulation

1. A **modulation source** is a signed byte which the control half holds for each voice. A **modulation** is a source multiplied by an amount from the program. Each parameter of a voice is a setting of the program plus its modulations, limited to the range of the parameter.

1. There are 16 sources:

   | Number | Source | Range |
   |---|---|---|
   | 0 to 2 | outputs of the LFOs | −128 to 127 |
   | 3 to 6 | values of the envelopes, without their fractional bits | −128 to 127 |
   | 7, 8 | velocity, and its entry in the steep table | 0 to 127 |
   | 9 | key, which follows a glide | 0 to 127 |
   | 10 | 4 × (key − 64), for keys limited to between 32 and 95 | −128 to 124 |
   | 11 to 13 | the wheel, the pedal and the external controller, of the part | 0 to 127 |
   | 14 | pressure, of the voice | 0 to 127 |
   | 15 | none | 0 |

1. In each pass the LFOs of a voice are advanced first, then its envelopes, and then its parameters are computed. The depth of an LFO thus follows an envelope one pass late.

1. The unit of pitch is 1/256 semitone. The pitch of an oscillator is the sum of its key, its tuning, the master tuning, the bend and two modulations. Each modulation is *sA*/2 rounded down, with *s* the source and *A* the signed byte of the amount.

1. The bend is the upper 7 bits of its message less 64, multiplied by 4 for each semitone of its range. The greatest value, 63, counts as 64.

1. A table in the low ROM gives the DOC frequency for each 1/16 semitone. A pitch halfway between two entries takes their mean, and one above the table is lowered by octaves.

1. The volume of an oscillator, from 0 to 127, is its setting plus the sum of *sA*/128 over two modulations. The table at `$F99D` turns it into the byte written.

1. The amounts of the filter and pan are signed numbers of 7 bits. With *a* for such an amount, the cutoff written is twice the setting, plus the sum of *sa*/64 over two modulations, plus *k* × key/64 for the setting *k* of keyboard tracking.

1. The **calibration** of a voice is a number from 0 up which is added to its cutoff. It stands for the difference between filter chips, and is 0 in the firmware oracle.

1. The pan written is 16 times the setting, which is from 0 to 15, plus *sa*/64 for its modulation. The resonance written is 4 times its setting, and has no modulation.

1. The level of a voice is 2*EV*/256, with *E* the value of the fourth envelope and *V* the volume of the part, multiplied by (2*F* + 3)/256 for the final level *F*. A negative *E* counts as 0. The table at `$F91D` turns the level into the byte written.

1. The sum of a parameter's modulations is rounded down once, except in pitch. The sums have 16 bits, and wrap in the few cases which exceed them.

1. As a note starts, its level and cutoff take their values at once. They move by steps from the next pass on.

## The DOC

1. The DOC turns its register writes into one output level per oscillator slot, at the chip's own clock.

1. A **slot** is the eight clock cycles, or 1 µs, in which one oscillator is serviced: its accumulator is advanced, a byte of wave ROM is fetched, and that byte is multiplied by the oscillator's volume.

1. A **frame** is one slot for each enabled oscillator, followed by two slots of memory refresh. With 24 oscillators enabled a frame lasts 26 µs, which is a rate of 38.46 kHz.

1. The OS enables 24 oscillators. The three oscillators of voice *v*, counted from 0, have the adjacent slots 3*v*, 3*v* + 1 and 3*v* + 2.

1. In an even voice, oscillators 1, 2 and 3 of the program take the second, third and first of these slots. With sync they take the first, second and third. In an odd voice the two orders are exchanged.

1. The wave ROM has four chips of 64 KB. Bit 6 of an oscillator's table register selects between the lower and upper pair, and bit 7 of a control register selects within the pair.

1. The board latches the second of these, so that it takes effect one slot late: a slot uses bit 7 of the control register of the slot before it, and the first slot of a frame uses that of the last. The firmware writes the bit a slot ahead to suit.

1. A write takes effect at the first slot of its oscillator after the time of the write.

1. The volume multiplication follows a curve with three regions. Low register values give a small inverted leak, values near 22 give a null, and higher values rise slightly faster than linearly.

## The hold stage

1. Each voice's slots charge a capacitor whose voltage is that voice's audio. A **voice channel** is one of the eight paths from the DOC's output multiplexer to a voice's filter, and the **hold voltage** is the voltage on its capacitor.

1. The capacitor is 0.01 µF, fed through 620 Ω and the resistance of the multiplexer switch. The time constant is thus at least 6.2 µs, while each oscillator is connected for at most one 1 µs slot in a frame.

1. The oscillators of a voice are therefore mixed by successive partial charging. The hold voltage moves a fraction of the way towards each oscillator's level in turn.

1. While the other voices are serviced, the capacitor drains through the filter's input, which is 4.5 kΩ to ground. In the 23 µs until its next slot the hold voltage falls to 0.6 of its value.

1. This gives a gentle lowpass response. With 100 Ω in the switch, and the strobe active for whole slots, the loss is 2.2 dB at 5 kHz and 5.7 dB at 10 kHz.

1. It also weights the oscillators by their order. The first of a voice is 2.1 dB quieter than the third, and the second 1.1 dB quieter.

## Control voltages

1. DAC writes become the filter, resonance, level and pan voltages through the board's resistors and capacitors. A **control voltage** is one of these four at the pin of a voice's filter chip.

1. The DAC spans 0 to 5 V in 256 steps, and each output is sampled and held between writes.

1. Each control voltage has its own network:
   - *filter frequency*: a divider of 20 kΩ, 1 kΩ to ground and 51 kΩ to −5 V, giving −92 to +142 mV;
   - *resonance*: a direct connection;
   - *level*: 20 kΩ into 0.1 µF, a time constant of 2 ms;
   - *pan*: 47 kΩ into 0.1 µF, a time constant of 4.7 ms.

1. Steps in filter frequency and resonance thus reach the chip as they are written, while steps in level and pan are rounded.

1. The filter frequency voltage passes the chip's rated maximum of 110 mV at DAC code 220.

## The voice circuit

1. A **voice circuit** is a CEM3379 with its surrounding components, which filters, amplifies and pans the hold voltage under the four control voltages.

1. The filter is four lowpass stages in a feedback loop, solved with no delay in the loop. Each stage is a transconductor driving a capacitor, with its output returned to its inverting input.

1. The current of a transconductor is a tanh of its input voltage, so that saturation takes place in every stage and resonance depends on signal level.

1. The transconductance is 200 µS at 0 mV and is exponential in the frequency control voltage, at 28.5 mV per factor of e, with a compression at the top of the range. The last stage has 1/75 of the transconductance and 1/70 of the capacitance of the others, so its cutoff is lower by about 7%.

1. Part of the input is added to the feedback signal, so that the passband drops by 6 dB as resonance rises to the point of oscillation.

1. The filter oscillates at a resonance voltage of 2.8 V in a typical chip, and between 2.2 V and 3.4 V across chips. The OS limits the resonance setting to 31, which is 2.43 V.

1. A 3.3 µF capacitor and 7.5 kΩ resistor couple the filter to the amplifier, giving a highpass near 6.4 Hz.

1. The gain of the amplifier is linear in its control voltage, from nothing at a threshold of 0.22 V to its full value at 5 V. Around the threshold the line passes smoothly into an exponential, which falls by 80 dB in 0.2 V.

1. The lowest level which the OS writes in play is 9, or 0.18 V. This is just below the threshold, so that a voice at that level is silent.

1. The pan follows the chip's control curves, which are linear in the middle and exponential towards the ends.

## The output stage

1. The eight voice circuits sum into two **mix buses**, left and right, each followed by the same chain of amplifiers.

1. The chain has four frequency-dependent elements:
   - a lowpass at 31 kHz in the summing amplifier;
   - a highpass at 15.4 Hz in the coupling to the volume amplifier;
   - a treble lift above 10.3 kHz in the same coupling;
   - a lowpass at 34 kHz in the final amplifier.

1. The master volume is a CEM3360 amplifier shared by all voices.

## The circuit oracle

1. The **circuit oracle** is a SPICE netlist of the analog board, from the DOC's output pins to the output jacks, which yields a reference waveform for any write stream.

1. A **reference waveform** is the voltage at a named node of the netlist over the duration of a write stream. The hold voltages, the filter outputs, the mix buses and the jacks are named nodes.

1. The slot levels of our DOC model drive the netlist, so that the netlist and the analog part of the sound half receive identical input.

1. The passive components, switches and operational amplifiers of the netlist are taken from the schematic. The filter stages and pan of the CEM3379 enter as transistor-level transconductors of the LM13700 type. The rest of the CEM3379, and the CEM3360, enter as behavioural models built from published characteristics.

1. The CEM3379 model is adjusted to the figures of its data sheet: 1% distortion at an input of 360 mV peak to peak, oscillation at 2.8 V, a 6 dB passband drop and a maximum output of 5 V peak to peak.

1. Agreement with a reference waveform thus tests how well our DSP solves the circuit. The fidelity of the chip models is a matter for the evidence behind their constants.

## Rates

1. The sound half runs at rates chosen for the circuit, and is band-limited down to the host's rate.

1. The **reference renderer**, in `oracle/sound/`, computes the whole sound half at the slot rate, and far more slowly than real time. The sound half of the plugin is tested against it.

1. The DOC and the hold stage run at the slot rate or an exact equivalent. The **engine rate** is the rate at which the voice circuits and output stage are solved.

1. The engine rate is high enough for the images of the DOC's frame rate, and the products of saturation, to be computed and then removed by the final band-limiting filter.

## Evidence

1. Every constant in the sound half carries its source and an **evidence grade**, which states how far it is trusted.

1. The grades, from most trusted to least, are:
   - *derived*: read from the SQ-80 schematic or ROM, or calculated from them;
   - *published*: given by a chip's data sheet;
   - *borrowed*: measured on a different machine or chip of the same type;
   - *fitted*: adjusted to match recordings of an SQ-80, or the curves of SQ8L;
   - *guessed*: chosen by ear or by plausibility.

1. The constants above are graded as follows:

   | Constant | Grade | Source |
   |---|---|---|
   | master clock, slot length | derived | digital schematic |
   | slots of each voice, steps in a pass | derived | OS ROM |
   | selection of wave ROM chips | derived | OS ROM and wave ROMs |
   | DOC volume curve | borrowed | Apple IIgs measurements, in MAME |
   | hold stage values | derived | analog schematic |
   | filter input resistance | published | CEM3379 data sheet |
   | multiplexer switch resistance | guessed | |
   | control voltage networks | derived | analog schematic |
   | cutoff law | published | CEM3379 data sheet |
   | transconductor in each stage | guessed | patent for the related CEM3372 |
   | passband drop, oscillation voltage | published | CEM3379 data sheet |
   | resonance limit | derived | OS edit routines, reported by Rainer Buchty |
   | slope of the level curve below its threshold, pan curves | published | CEM3379 data sheet |
   | threshold of the level curve | fitted | SQ8L level curve, divided by the OS table |
   | cutoff compression | fitted | SQ8L cutoff table |
   | scale of the tanh | guessed | |
   | output stage corners | derived | analog schematic |

1. A constant is replaced when evidence of a better grade is found for it.

## Two engines

1. Every program can play through either of two engines. The **SQ8L engine** is the existing one, as described in `docs/modules/`. The **hardware engine** is the control half and sound half together.

1. The output of the SQ8L engine is unchanged to the bit, and its regression tests apply as before.

1. A project or program saved before the hardware engine existed plays through the SQ8L engine.

## Extensions

1. An **extension** is a feature of SQ8L or of the port which the SQ-80 lacks. Extensions enter at named points outside the hardware model.

1. There are three such points: the inputs of the control half, the write stream, and the number of voice circuits. A program which uses no extension gives the control half exactly what the SQ-80 would hold in memory.

## Open

### The write stream

1. Where in its 1 µs cycle does the DOC change from one oscillator to the next, relative to the end of a write? If the two do not coincide, a write can land in the middle of its oscillator's slot.
1. How are writes timed when the host's block is short, and how much latency does this need?
1. Is the recorded format text, for reading, or binary, for size?
1. Would users enjoy exporting write streams, or importing them from a real SQ-80?

### The firmware oracle

1. Do OS 1.3, 1.7 and 1.8 differ in sound, and does the ESQ-1's 3.5?
1. Which scenarios are enough? Could they be generated at random until every branch of the firmware's voice code is reached?
1. Is it proper to publish hashes, or full reference streams, produced by the ROM?
1. Which of SQ8L's factory programs load into the real OS without loss? In eight of its copies of the OS's own 40, a negative amount for the filter or pan has lost its sign.

### The control half

1. How does the sequencer change the length of a pass, if a scenario is ever to play one?
1. What does the host do with All Sound Off, which is controller 120? The OS ignores it, and so does SQ8L.
1. In SQ8L the controllers 8, 11 and 74 act on the pan, level and cutoff of every program, whether or not it names them. What becomes of them in the hardware engine?
1. What do sounding notes do when the program is changed or edited? In the ROM a note seems to copy most of its settings as it starts, so that an edit would be heard from the next note. Is that what the plugin should do?
1. In what form does the engine carry the clock? The one we have reads the ROM, which the plugin cannot ship. The cycles of each stretch between two branches could be made into a table.
1. How does a host's event become bytes with times? The notes of a chord on the wire arrive about 1 ms apart, or 0.6 ms with running status.
1. Does a voice of the plugin have a calibration other than 0?
1. Is there an audible lag between the filter and the amplifier, whose steps are 20 µs apart, and the pitch and volume, which come up to 3 ms before or after?
1. Does the plugin offer layers and splits, given that an instance has one program? The control half has them, as the OS does. SQ8L loses them when it converts a program. One way with no change to the editor is to keep them on import, and to take the other programs from the same bank.
1. Does the plugin keep the spread of a chord, or can its notes start together? The control half has the spread, as the OS does.
1. Is the 4.1 ms between the notes of a chord true of a real SQ-80? A recording of a chord would show it.
1. Does a stolen voice click to the ear, and is SQ8L's fade of 5 ms offered as an extension?
1. How are voices beyond eight chosen? The rules for notes hold for any number, but the OS's lists have eight.
1. With a part for each channel, a channel can start a new note while an old one is in its release. Is the bend then `HELD` by default, so that the old note stays in tune?
1. Does the plugin offer the MIDI mode `MONO`, for controllers which send each note on a channel of its own?
1. How much of `ModFollower` already agrees with the ROM?

### The DOC

1. The last enabled oscillator is heard three times on an Apple IIgs. On an SQ-80 this would be the third oscillator of the eighth voice. Is it heard so there?
1. Does the IIgs volume curve hold with the SQ-80's external volume and reference circuit, and what does its trimmer adjust?
1. SQ8L has a floor of similar size to the leak, but with positive sign. Was the sign lost in a measurement of level alone?
1. Is the volume curve the same for each chip, and for each data value?
1. How linear is the DOC's 8-bit converter?
1. What does the output do between slots, and during memory refresh?
1. How exactly do sync and AM behave when the oscillators involved are in the order which the OS uses?
1. Does SQ8L's *AM bug* arise from the late latch of the wave ROM selection?

### The hold stage

1. For how much of a slot is the channel strobe active?
1. What is the resistance of the 4051 switch, and does it vary with signal enough to distort?
1. How much charge leaks between neighbouring voices, and is this the crosstalk owners describe?
1. The filter's input resistance varies by 25% between chips, which moves the loss at 10 kHz between 4.9 and 6.5 dB. Does each voice get its own?
1. Is SQ8L's *muffle* shelf an approximation to this stage?
1. Is the treble lift in the output stage there to make good the loss in this one?
1. Do the unequal weights show up in recordings? The same wave at the same level on oscillator 1 and then on oscillator 3 would tell, and the difference also gives the length of the strobe: 2.1 dB for whole slots, and 1.1 dB for half slots.

### Control voltages

1. How long does the SSM2300 take to settle, and how far does it droop between service passes?
1. Do the DAC and multiplexers put audible glitches on the voices?
1. Is the zipper noise of unsmoothed filter steps part of the sound people love, and should it have a control?
1. What supply ripple reaches the −5 V rail, and hence the cutoff?

### The voice circuit

1. Is the CEM3379's stage the same as the CEM3372's, on which our transconductor is based?
1. Is each filter stage a tanh, a tanh with some asymmetry, or a circuit of transistors? In the netlist, transistor stages distort more than the tanh: 2.9% against 1.6%, for a sine of 90 mV peak at half the cutoff, without resonance. The parameters of the transistors are guessed.
1. What is the scale of the tanh? The data sheet gives distortion at one level, and does not state the frequency or resonance of the test.
1. Where are the internal gains and attenuators, given a passband gain of 7.5 and an output swing of 5 V?
1. How does the resonance amplifier saturate? With a linear one, the netlist's pitch of oscillation falls to 0.6 of the cutoff at 5 V, while the data sheet equates the two. A limit of 25 to 50 mV on the feedback keeps the pitch within 10%.
1. What are the signal levels inside, and does an ordinary program drive the filter hard?
1. Which oscillation voltage do we choose, or does each of the eight voices get its own?
1. Do we allow resonance settings up to 63, which the hardware accepts but the OS editor does not offer?
1. How do the input levels of the ESQ-1 and SQ-80 differ, and is that why the ESQ-1 is said to have more punch?
1. Is SQ8L's compression at the top of the range a property of the chip driven past its rating, or of how it was measured?
1. What are the pan curves, and how do the two sides sum at the centre?
1. What is the gain of the amplifier at 0.2 V, where the exponential part of its curve meets the line? Our curve has −56 dB, fitted to SQ8L, and the data sheet has about −20 dB. The two differ most in the quiet ends of notes.
   - *For the lower gain*: SQ8L's level curve, once the OS table is divided out, is a line in the control voltage to a correlation of 0.9995, and it heads for zero at 0.22 V.
   - *For the lower gain*: the OS halts the oscillators of a released voice at a level of 0.18 V. By the data sheet the voice would be cut off there at about −29 dB, which should be audible.
   - *Against it*: the data sheet is for the chip itself, and we do not know how SQ8L's curve was obtained.
1. How much does the amplifier's threshold vary between chips? The data sheet gives 30 to 140 mV for the voltage of least gain.
1. Does the amplifier leak when closed, and does the control voltage thump?
1. How far does cutoff drift with temperature?
1. When does the OS calibrate the filters? Rainer Buchty describes a hidden function which does so on request, and says that the result keeps the filter from oscillating. A routine of the ROM makes each filter oscillate, and adjusts its cutoff to a fixed pitch. By a count of its cycles this is 3.6 to 3.9 kHz, at a DAC code of 144 in a voice without calibration. Our cutoff law gives 3.7 kHz there. Does the count hold when the routine is run?
1. Which patents, die photographs or recreated chips can tell us more about the CEM3379?
1. How is the loop solved: a fixed number of iterations, a table, or a wave digital filter?

### The output stage

1. Does anything here clip with eight loud voices, or are the clamping diodes never reached?
1. How loud are the DOC, filter and amplifier noise floors, and should they be on by default?
1. Is the master volume fixed, so that the noise beneath it is fixed too?
1. Do we model the mono connection of the two jacks?

### The circuit oracle

1. Is ngspice fast enough? A second of audio with switches changing every microsecond could be very slow.
1. Can one voice stand for all eight, with the full board run only for crosstalk?
1. How closely must our DSP agree with the netlist, and in what measure: error, spectrum, or both?
1. How do we keep the netlist and the DSP from sharing the same mistake about the chip?
1. Are reference waveforms committed, or regenerated on demand?

### Rates

1. Is the engine rate a multiple of the host rate, of the frame rate, or neither?
1. How much processor time per voice is acceptable, and is there a lower-quality setting?
1. Can the voice circuits be vectorised, eight at a time?
1. How much latency may the band-limiting filter add?
1. Does rendering at different host rates have to give the same sound to within a stated error?
1. Do the frame-rate images reach the jacks of a real SQ-80, and are any of them audible?

### Evidence

1. Where the reference renderer and SQ8L differ, which is right? `oracle/sound/compare.py` compares them on the OS's first eight programs, by the level of each octave relative to the total, in the held chord without its first 0.1 s. Most programs agree to about 3 dB in every octave. The reference renderer has FLOON 5 to 13 dB darker above 1 kHz, CLIOPE 7 dB weaker from 4 to 8 kHz, and MALLET 4 to 7 dB stronger above 250 Hz. With SQ8L's oscillator volume curve in the reference renderer, FLOON is 3 dB darker from 2 to 4 kHz and within 1.2 dB above that, but still 9 dB darker from 1 to 2 kHz. MALLET is then 2 to 5 dB stronger, and CLIOPE is unchanged.
1. Which volume curve is right for the DOC, the one measured on the Apple IIgs or SQ8L's? MALLET would tell, as an envelope takes its sustained oscillator down through the quiet end of the curve. A held note falls 26 dB in 0.8 s in the reference renderer and 21 dB in SQ8L, and the difference goes when the renderer is given SQ8L's curve.
1. Which recordings of a real SQ-80 can we find, with a known program and notes, and no effects?
1. Chris Hülsbeck made a direct comparison of an SQ-80 and SQ8L. Can its programs be identified?
1. Would the owners mentioned on upstream issue 41, or Rainer Buchty himself, help with measurements?
1. What is the shortest set of test programs which would settle most of the *guessed* constants in one recording session?
1. How different are two SQ-80s from each other, and what then does *accurate* mean?
1. Are grades kept in this doc, in the code beside each constant, or in a data file?

### Two engines

1. Is the engine chosen by the program, by the instance, or by the program with an override for the instance, as polyphony is?
1. What does a new instance start with?
1. Can the engine change while notes sound?
1. How are the levels of the two engines matched, so that comparison by ear is fair?
1. What is it called in the menu?
1. What becomes of the EMU page's options, some of which choose between emulation methods in SQ8L?
1. Does the factory SQ-80 bank default to the hardware engine?
1. Do we offer ESQ-1 behaviour as a third choice?
1. What must we keep compatible for a later merge with upstream, which plans a filter type stored in each program?

### Extensions

1. Do voices beyond eight get further voice circuits on the same DOC frame, or a second whole machine?
1. With more than eight voices, does each group of eight have its own control half, and hence its own timing?
1. Is SAT placed after the voice circuit, or retired in favour of driving the filter?
1. Do envelope SHAPE, extra LFO waves and HUMAN enter as inputs to the control half?
1. Is reverse playback possible as a change to the write stream, or does the DOC need a new mode?
1. How does tempo sync act on envelopes whose times are the firmware's own?
1. MTS-ESP retunes each voice by its resampling clock. All voices of a real DOC share one clock, so where does retuning go?
1. Are there tempting extensions which only this engine makes possible, such as voice spread, component ageing or circuit bending?
