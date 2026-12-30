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

- 2026-12-30 oracle: confirm the OS's envelope and LFO rules on random programs (§ The control half)
- 2026-12-30 oracle: load our own programs by SysEx, and hash reference streams (§ The firmware oracle)
- 2026-12-30 oracle: measure releases against the held note, and compare cutoffs (§ Evidence)
- 2026-12-30 oracle: compare the OS's envelopes and levels with SQ8L's (§ The control half)

## Queued (current phase)

1. Find the rules which take the 16 modulation sources to the values written: pitch, oscillator volume, filter
   frequency, resonance, level and pan. Confirm them on random programs, by extending `oracle/firmware/rules.py`
   from the envelopes and LFOs to the bytes of a voice which plays one note. Then compare the same values with
   SQ8L's, and explain what differs. The code starts from `$F3FD`, `$EB48` and `$EFCB`. (§ The control half)
2. Find what a note does on a voice which is already in use, and confirm it in the same way: which voice is stolen,
   which flags of the program let envelopes, oscillators and LFOs go on, and how mono and glide act. State too the
   DOC registers written as a note starts, sync and AM included, and what makes up the delay from the MIDI note.
   Compare with SQ8L. The code starts from `$E9E4` and `$E9E9`. This is the last item of the phase.
   (§ The control half)
