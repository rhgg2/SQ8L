# The hardware engine — an SQ-80 split where the SQ-80 splits

> opened: 2026-12-30 · status: sketch

**The hardware engine models the SQ-80 as two halves joined by the bytes its firmware writes: a control half that produces the same writes as the real OS, and a sound half that turns those writes into audio as the DOC and the analog board do.**

## The write stream

1. The engine is two halves whose only connection is a timed sequence of byte writes. The **control half** receives MIDI and a program, and emits the sequence. The **sound half** receives the sequence, and emits audio.

1. A **write** is an address, a byte and a time. The address is either a register of the DOC — the ES5503 oscillator chip — or one of the 32 outputs of the CV DAC, which are four per voice: filter frequency, resonance, level and pan.

1. The time of a write is counted in cycles of the 8 MHz master clock, from which the DOC is also clocked.

1. A **write stream** is a sequence of writes in order of time. It can be recorded to a file and played into the sound half without the control half present.

## The firmware oracle

1. The **firmware oracle** is the SQ-80 OS 1.8 ROM running in an emulated 6809, with every write to the DOC and the CV DAC logged. It extends the method of `oracle/`, which runs the original plugin in the same way, to the original instrument.

1. A **scenario** is a program, a script of timed MIDI events and a duration. The **reference stream** of a scenario is the write stream which the firmware oracle logs for it.

1. The ROM is supplied by the developer, as `SQ8L.dll` is for the existing tests. The repository holds hashes of reference streams.

## The control half

1. The control half is new code whose write stream conforms to the reference stream in every scenario.

1. A **service pass** is one round of the firmware's work on a sounding voice: its envelopes, LFOs and modulations are advanced, and the resulting bytes are written.

1. A write stream **conforms** to a reference stream when each service pass writes the same bytes to the same addresses in the same order, and the time of each write is within a stated tolerance.

1. All arithmetic is in integers of the firmware's widths. The firmware's own tables, such as the 128-entry oscillator volume table at `$F99D`, give the values written.

## The DOC

1. The DOC turns its register writes into one output level per oscillator slot, at the chip's own clock.

1. A **slot** is the eight clock cycles, or 1 µs, in which one oscillator is serviced: its accumulator is advanced, a byte of wave ROM is fetched, and that byte is multiplied by the oscillator's volume.

1. A **frame** is one slot for each enabled oscillator, followed by two slots of memory refresh. With 24 oscillators enabled a frame lasts 26 µs, which is a rate of 38.46 kHz.

1. A write takes effect at the first slot of its oscillator after the time of the write.

1. The volume multiplication follows a curve with three regions. Low register values give a small inverted leak, values near 22 give a null, and higher values rise slightly faster than linearly.

## The hold stage

1. Each voice's slots charge a capacitor whose voltage is that voice's audio. A **voice channel** is one of the eight paths from the DOC's output multiplexer to a voice's filter, and the **hold voltage** is the voltage on its capacitor.

1. The capacitor is 0.01 µF, fed through 620 Ω and the resistance of the multiplexer switch. The time constant is thus at least 6.2 µs, while each oscillator is connected for at most one 1 µs slot in a frame.

1. The oscillators of a voice are therefore mixed by successive partial charging. The hold voltage moves a fraction of the way towards each oscillator's level in turn, and stays constant while other voices are serviced.

1. This gives a lowpass response whose strength depends on how many slots of a frame the voice channel receives, and an uneven weighting of oscillators by their order in the frame.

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

1. The amplifier and the pan follow the chip's control curves, which are exponential near zero and linear above.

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
   | DOC volume curve | borrowed | Apple IIgs measurements, in MAME |
   | hold stage values | derived | analog schematic |
   | control voltage networks | derived | analog schematic |
   | cutoff law | published | CEM3379 data sheet |
   | transconductor in each stage | guessed | patent for the related CEM3372 |
   | passband drop, oscillation voltage | published | CEM3379 data sheet |
   | resonance limit | derived | OS edit routines, reported by Rainer Buchty |
   | level and pan curves | published | CEM3379 data sheet |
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

1. Does the firmware read anything back from the DOC which affects sound, such as oscillator interrupts or halt bits? If so the stream needs a return path.
1. Is a write's time the start or the end of its bus cycle, and does the DOC arbiter delay it?
1. Can a write land in the middle of its oscillator's slot, and what happens then?
1. How are writes timed when the host's block is short, and how much latency does this need?
1. Is the recorded format text, for reading, or binary, for size?
1. Would users enjoy exporting write streams, or importing them from a real SQ-80?

### The firmware oracle

1. Which 6809 emulator: MAME driven by a script, a small library, or our own?
1. How much of the DUART, keyboard processor and floppy controller has to be faked before the OS boots?
1. How do we load a program: by SysEx, or by placing it in RAM?
1. Does the emulated 6809 have to be cycle-exact, and does the DOC arbiter stretch its clock?
1. Do OS 1.3, 1.7 and 1.8 differ in sound, and does the ESQ-1's 3.5?
1. Which scenarios are enough? Could they be generated at random until every branch of the firmware's voice code is reached?
1. Is it proper to publish hashes, or full reference streams, produced by the ROM?
1. Which of SQ8L's factory programs load into the real OS without loss?

### The control half

1. What is the true rate of service passes? SQ8L uses 83.59 Hz.
1. Is each filter target computed at half that rate, and reached in four equal DAC steps, as a reading of the OS listing suggests?
1. Do envelopes run in a different firmware task from filter writes, and at a different rate?
1. Does the rate drop with more sounding voices, or while the sequencer runs, and do we want that?
1. Are voices serviced all together, or spread over the period?
1. In what order are oscillator, filter and amplifier bytes written within a pass, and is there an audible lag between them?
1. What is the delay from a MIDI note to its first write, and how much does it jitter?
1. Are LFOs per voice or shared, and what state survives from one note to the next?
1. Where does the firmware's random number come from, and how is it seeded for a test?
1. How does the firmware steal voices, and does it click?
1. How are layers and splits handled, given that a plugin instance has one program?
1. What timing tolerance is inaudible, and how do we find out?
1. How much of `Env`, `Lfo` and `ModFollower` already agrees with the ROM?
1. Do we disassemble the ROM, or infer its behaviour from streams alone?

### The DOC

1. How many oscillators does the OS enable: 24, or more so as to park the last one?
1. The last enabled oscillator is heard three times on an Apple IIgs. Is it on an SQ-80, and on which voice?
1. Which slots do a voice's three oscillators occupy: adjacent ones, or eight apart?
1. Does the IIgs volume curve hold with the SQ-80's external volume and reference circuit, and what does its trimmer adjust?
1. SQ8L has a floor of similar size to the leak, but with positive sign. Was the sign lost in a measurement of level alone?
1. Is the volume curve the same for each chip, and for each data value?
1. How linear is the DOC's 8-bit converter?
1. What does the output do between slots, and during memory refresh?
1. How exactly do sync and AM behave when the oscillators involved are in the order which the OS uses?
1. What is the cause of SQ8L's *AM bug*, and does it arise from the wave ROM bank latch on the schematic?

### The hold stage

1. For how much of a slot is the channel strobe active?
1. What is the resistance of the 4051 switch, and does it vary with signal enough to distort?
1. How much charge leaks between neighbouring voices, and is this the crosstalk owners describe?
1. Does the hold voltage droop into the filter's input between frames?
1. Is SQ8L's *muffle* shelf an approximation to this stage?
1. Is the result too dull? If so, which of our assumptions about timing is wrong?
1. Do unequal oscillator weights show up in recordings?

### Control voltages

1. How long does the SSM2300 take to settle, and how far does it droop between service passes?
1. Do the DAC and multiplexers put audible glitches on the voices?
1. Is the zipper noise of unsmoothed filter steps part of the sound people love, and should it have a control?
1. What supply ripple reaches the −5 V rail, and hence the cutoff?

### The voice circuit

1. Is the CEM3379's stage the same as the CEM3372's, on which our transconductor is based?
1. What is the scale of the tanh? The data sheet gives distortion at one level, and does not state the frequency or resonance of the test.
1. Where are the internal gains and attenuators, given a passband gain of 7.5 and an output swing of 5 V?
1. How does the resonance amplifier saturate? With a linear one, the netlist's pitch of oscillation falls to 0.6 of the cutoff at 5 V, while the data sheet equates the two. A limit of 25 to 50 mV on the feedback keeps the pitch within 10%.
1. What are the signal levels inside, and does an ordinary program drive the filter hard?
1. Which oscillation voltage do we choose, or does each of the eight voices get its own?
1. Do we allow resonance settings up to 63, which the hardware accepts but the OS editor does not offer?
1. How do the input levels of the ESQ-1 and SQ-80 differ, and is that why the ESQ-1 is said to have more punch?
1. Is SQ8L's compression at the top of the range a property of the chip driven past its rating, or of how it was measured?
1. What are the pan curves, and how do the two sides sum at the centre?
1. Does the amplifier leak when closed, and does the control voltage thump?
1. How far does cutoff drift with temperature?
1. Does the tuning line through 160 kΩ mean that the OS calibrates each filter at power-up?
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
