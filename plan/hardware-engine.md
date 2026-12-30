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
   filter, the saturation of its resonance, and the length of the channel strobe. Settled when each
   has evidence from a real SQ-80, or we agree to leave it to the ear.
3. **Phase 3 — What is the engine in the plugin?** (§ Two engines, § Rates, § Extensions) — its cost
   in real time, its voices beyond eight, and its place beside the SQ8L engine. Settled when the
   design doc could be planned as a build.

## Landed  (newest first; prune below ~4)

- 2026-12-30 oracle: compare the OS's envelopes and levels with SQ8L's (§ The control half)
- 2026-12-30 oracle: open the voice amplifier at 0.22 V, linear above (§ The voice circuit)
- 2026-12-30 oracle: play the ROM's write stream through a reference sound half (§ Rates)
- 2026-12-30 oracle: run the SQ-80's OS ROM and log its writes (§ The firmware oracle)

## Queued (current phase)

1. Explain the endings of FLOON and MALLET, whose levels agree with SQ8L's. Measure the fall in a way which
   beating does not upset, and see whether FLOON's difference survives. Then compare the filter's cutoff in
   the two engines through MALLET's release. (§ Evidence)
2. Load a program of our choosing into the OS, by SysEx if it will take it. Then record the write
   stream of a scenario, and keep its hash as a test. (§ The firmware oracle)
3. With programs which isolate one LFO each, find at what rate and in which firmware task they advance,
   and compare them with `src/engine/Lfo.cpp`. Confirm the rules of the envelopes before the release too.
   (§ The control half)
