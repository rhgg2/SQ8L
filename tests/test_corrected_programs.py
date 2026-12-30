"""Port addition: corrected copies of the SQ-80 factory programs whose negative filter and pan amounts are positive
in the original's bank D. The original has nothing to compare against, so these are checks of the contract in
docs/modules/library.md.

Usage: test_corrected_programs.py
"""
import ctypes
import sys

from harness import LIB_PATH

PROGRAMS, SIZE = 512, 540
BANK_D, FACTORY = 384, 40
NAME = range(0x02, 0x12)
AMOUNTS = (0x10c, 0x10f, 0x139)  # docs/modules/program.md: two of the filter, one of the pan

failures = 0
library = ctypes.CDLL(LIB_PATH)
library.sq8l_lib_new.argtypes, library.sq8l_lib_new.restype = [ctypes.c_char_p, ctypes.c_int], ctypes.c_void_p
library.sq8l_lib_programs.argtypes = [ctypes.c_void_p]
library.sq8l_lib_programs.restype = ctypes.POINTER(ctypes.c_uint8)
for name in ("sq8l_lib_add_corrected_programs", "sq8l_lib_free"):
    getattr(library, name).argtypes, getattr(library, name).restype = [ctypes.c_void_p], None


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def programs(handle):
    raw = ctypes.string_at(library.sq8l_lib_programs(handle), PROGRAMS * SIZE)
    return [raw[start:start + SIZE] for start in range(0, len(raw), SIZE)]


def name_of(program):
    return program[3:3 + program[2]].decode()


handle = library.sq8l_lib_new(None, 0)
before = programs(handle)
library.sq8l_lib_add_corrected_programs(handle)
after = programs(handle)
library.sq8l_lib_free(handle)

changed = [i for i in range(PROGRAMS) if before[i] != after[i]]
check("only the slots after the 40 factory programs change", changed == list(range(BANK_D + FACTORY, BANK_D + FACTORY + 8)),
      changed)

affected = [program for program in before[BANK_D:BANK_D + FACTORY] if any(program[at] > 63 for at in AMOUNTS)]
added = [after[i] for i in changed]
check("each affected program has a copy, in order, and says so",
      [name_of(program) for program in added] == [name_of(program) + " FIX" for program in affected],
      [name_of(program) for program in added])

pairs = list(zip(affected, added))
different = {at for old, new in pairs for at in range(SIZE) if old[at] != new[at] and at not in NAME}
check("a copy differs in its amounts alone", bool(different) and different <= set(AMOUNTS), sorted(map(hex, different)))

signed = [(old[at], ctypes.c_int8(new[at]).value) for old, new in pairs for at in AMOUNTS]
check("amounts over 63 become the negative numbers they stand for",
      len(signed) == 24 and all(new == (old - 128 if old > 63 else old) for old, new in signed), signed)

print(f"{failures} failed")
sys.exit(failures > 0)
