# Decisions

**This is the dated log of design decisions, newest first.**

- **2026-12-30** — The hardware engine is a second engine beside the SQ8L engine, split at the bytes
  the SQ-80 firmware writes to the DOC and the CV DAC. Its control half is our own code, tested
  against the OS ROM running in an emulator; its analog half is tested against a SPICE netlist. It
  is developed independently of upstream, with a later merge in view.
