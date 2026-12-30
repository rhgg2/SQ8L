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

- 2026-12-31 oracle: let the control half take any controller (§ Parts)
- 2026-12-31 oracle: run the control half on an exact clock of its own (§ The control half)
- 2026-12-30 oracle: confirm the OS's choice of voices, with glides and layers (§ Notes)
- 2026-12-30 oracle: hold controllers by part, and confirm tuning and bend settings (§ Parts)

## Queued (current phase)

1. Give the MIDI mode `MONO` its global channel. By the code at `$8CFB` it is the channel below the base channel, held in `$23`,
   and it takes no notes. A controller there is stored in the parts of all eight tracks (`$8F74`). Confirm this, and have
   `control.py` follow its values and its timing, with messages on that channel in the `MONO` scenarios of
   `tests/scenarios.py`. `apply` in `firmware.py` must set `$23`, as `$8A2F` does.
   Two things look like bugs of the ROM, and have only been read. The sustain pedal is stored in every part, but its lifting is
   sent with the X that the loop leaves (`$8F21`), which is no part, so that the notes it holds would not be released. Channel
   pressure has no part either, and would reach no voice and be stored at `$000B`. Run both. If they are bugs, agree what
   the control half does instead, and list them as exceptions in the design doc. State the global channel there. This is the last
   item of the phase. (§ Parts, § The control half)
