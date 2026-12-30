# Decisions

**This is the dated log of design decisions, newest first.**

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
