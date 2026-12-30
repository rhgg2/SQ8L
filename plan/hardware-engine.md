# Hardware engine, the spike — plan

> source: `design/hardware-engine.md` — the model and its open questions are there, and
> `oracle/NOTES.md` has the evidence and the dead ends.

This plan is for a spike, so its phases are questions. A phase lands when its question has an answer
which the design doc can state. Queued holds two or three experiments at most, since each result
reorders the rest.

The spike ends with phase 3. The design doc is then an ordinary design, and a new plan covers the
building of the engine.

## Phases

1. **Phase 1 — Does our picture of the firmware hold for any program?** (§ The control half) —
   settled when programs of our choosing load into the OS, and its envelopes, LFOs and modulations
   are either matched by SQ8L's or their differences explained.  ← in flight
2. **Phase 2 — What are the guessed constants of the sound half?** (§ Evidence) — the drive into the
   filter, the saturation of its resonance, and the length of the channel strobe. With them goes the
   DOC's volume curve, which is borrowed from the Apple IIgs and differs from SQ8L's at the quiet end.
   Settled when each has evidence from a real SQ-80, or we agree to leave it to the ear.
   Two experiments are proposed for its queue:
   - Render some programs with three versions of the filter's stages, and compare them by ear: the tanh, the tanh
     with an asymmetry fitted to the transistor netlist, and the transistors themselves, solved in our own code.
     First find which harmonics the transistors add. We lean towards transistors. (§ The voice circuit)
   - Search for evidence of the CEM3379's own circuit, its resonance path included, in patents, die photographs and
     recreated chips. The transistor stage is from the CEM3372's patent, with guessed parameters. (§ The voice circuit)
3. **Phase 3 — What is the engine in the plugin?** (§ Two engines, § Rates, § Extensions) — its cost
   in real time, its voices beyond eight, and its place beside the SQ8L engine. Settled when the
   design doc could be planned as a build.

## Landed  (newest first; prune below ~4)

- 2026-12-31 oracle: run the control half on an exact clock of its own (§ The control half)
- 2026-12-30 oracle: confirm the OS's choice of voices, with glides and layers (§ Notes)
- 2026-12-30 oracle: hold controllers by part, and confirm tuning and bend settings (§ Parts)
- 2026-12-30 oracle: confirm the OS's modulation rules on random programs (§ Modulation)

## Queued (current phase)

1. Let the control half take any controller. By the code at `$8E05` the OS ignores a number which has no part in the model,
   except that 6 and 96 to 101 edit the program on the panel, when they come on the base channel, with the MIDI ENABLE
   setting at its last choice and one page of the panel open (`$A8` = 1). Confirm that the rest are ignored, with random
   numbers in the scenarios of `tests/scenarios.py`, and have `control.py` follow their timing where it now stops with an
   error. Make the number of the external controller a setting (`$E0`), which is 2 throughout at present, and try others,
   among them numbers which the OS already uses. State in the design doc what is ignored, and that editing by MIDI is left
   out. This is the last item of the phase. (§ Parts, § Open: The control half)
