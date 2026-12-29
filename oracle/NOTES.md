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
| `firmware/disassemble.py` | disassembles the ROM, and finds bytes in it |
| `sound/play.py`, `tests/test_sound.py` | plays the ROM's writes through the reference sound half |
| `sound/compare.py` | the same against the SQ8L engine, with an optional variant of `sound.cpp` |
| `tests/test_cpu6809.py` | our 6809 against another emulator |

Each file's header has its command. The downloads are in `original/sq80/`, which git ignores: the OS
and wave ROMs, the schematics, the service manual, the CEM3379 data sheet, and MAME's `esq1.cpp` and
`es5503.cpp`. The OS ROMs and documents are from `https://www.buchty.net/ensoniq/`.

## Map of OS 1.8

Addresses are in the fixed upper half of the ROM. `Y` is a voice's record: eight of them, 231 bytes
apart from `$4070`.

| Address | What is there |
|---|---|
| `$853D`, `$F6F8` | IRQ and FIRQ handlers |
| `$83F3` | switch to the next task; the tasks are cooperative |
| `$86D2` | asks the keyboard processor to calibrate, and waits for a byte of `$C0` or more |
| `$EA4D` | the voice loop, which runs service passes without a timer |
| `$F3FD` | computes one voice, ending in its pitch, first volume step and first pan step |
| `$F1AB` | second volume and pan step of a voice, and its resonance |
| `$F1DE` | one of the four level and filter steps, for all eight voices |
| `$F23B` | three calls for one voice in each pass, so each voice's turn is every 96 ms; purpose unknown |
| `$EFCB` | computes a voice's level code |
| `$F91D` | table of 128: level to DAC code, from 9 to 255 |
| `$F99D` | table of 128: oscillator volume to DOC volume |

The DAC addresses are `$68F0` filter, `$68E8` resonance, `$68D8` pan and `$68B8` level, plus the voice.
The header comment of MAME's `esq1.cpp` exchanges the last two; its code is right. MAME also labels
the converter's battery input 5, while the OS reads it at 4.

## How the findings were reached

### The CPU clock and the DOC arbiter

Read from the digital schematic. `CPUE` follows the DOC's `CAS`, and `U11A` holds it through a cycle
addressed to the DOC. That `CAS` pulses twice in a slot is inferred, from the 2 MHz grade of the
processor and MAME's clock.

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

### Comparisons with SQ8L

The two engines must start the phrase at the same instant. The first files compared, in
`oracle/out/first-sound/`, have SQ8L 50 ms late, and decays measured from them against `play.py` were
wrong by up to 11 dB. The attack must also be left out when octaves are compared, as it masks the
differences in the held sound.

## What rests on SQ8L

Agreement with SQ8L is no evidence for these, as they were fitted to it:

- the threshold of the amplifier, 0.22 V;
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

- Chris Hülsbeck's recording of an SQ-80 against SQ8L, `files/sq8l/SQ80vsSQ8L.mp3` on Buchty's site.
  Nobody has analysed it.
- Upstream issue 41 has Rainer Buchty's reading of the OS listing. It mentions Ole on KvR, who probably
  still has an SQ-80, and someone with an ESQ-1. Its rate of 42 Hz for filter targets is not what the
  ROM does: they are refreshed at every pass.
- The fork `Poonna/SQ8L-X` has a nonlinear CEM3379 filter, with a calibration stated to be a guess.
- `mo0kid/wave` has a CEM3387 model with an ngspice comparison, `docs/cem3387-filter.md`. It is GPL-3,
  so we take ideas from it and no code.
