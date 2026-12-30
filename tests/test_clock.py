"""Confirms the clock of the control half: its whole write stream is that of the SQ-80's OS, equal in every address, byte and
time. Nothing is taken from the OS as it runs. The control half has the program, the settings and the MIDI alone.

Needs a C++ compiler, and the OS 1.8 ROM archives in original/sq80/rom/.
Usage: uv run --no-project --with numpy python tests/test_clock.py [SCENARIOS]
"""
import sys

from scenarios import (CHANNEL_PRESSURE, CONTROLLER, EDITING_NUMBERS, NOTE_OFF, NOTE_ON, PART_NUMBERS, controller_message,
                       random_scenario)

from clock import Code
from control import ControlHalf
from firmware import MASTER_CLOCK, PORTS, Scenario, Settings, factory_programs, load_library, reference_stream

NO_OUTPUT = 0xf8  # the DAC's address when none of its outputs is selected
OPENING = 0.05  # seconds, in which a scenario sets its controllers

failures = 0
library = load_library()
code = Code(library)


def check(claim, holds, detail):
    global failures
    failures += not holds
    print(f"{'ok  ' if holds else 'FAIL'} {claim}: {detail}")


def expected_stream(scenario):
    stream = reference_stream(library, scenario)
    address = stream["address"] & 0xff
    chosen = (stream["port"] == PORTS.index("doc")) | (address < NO_OUTPUT)
    return list(zip(*(field[chosen].tolist() for field in (stream["time"], address, stream["value"]))))


def difference(scenario):
    """The first write which differs, or None, and how many writes the OS made."""
    expected, end = expected_stream(scenario), round(scenario.duration * MASTER_CLOCK)
    half = ControlHalf(code, scenario)
    try:
        half.run(end)
    except LookupError as error:
        return str(error), len(expected)
    found = [write for write in half.stream if write[0] < end]
    if found == expected:
        return None, len(expected)
    place = next((i for i, pair in enumerate(zip(found, expected)) if pair[0] != pair[1]), min(len(found), len(expected)))
    return (place, found[place:place + 1], expected[place:place + 1]), len(expected)


def varied(scenario, index):
    """Lifts half of the keys by a velocity of 0, and leaves the controllers of a third of the scenarios as they boot."""
    messages = []
    for place, (time, message) in enumerate(scenario.messages):
        if message[0] & 0xf0 == NOTE_OFF and place % 2:
            message = [NOTE_ON | message[0] & 15, message[1], 0]
        if time > OPENING or index % 3:
            messages.append((time, message))
    return scenario._replace(messages=messages)


found, count = difference(Scenario(factory_programs()[0], [], 8))
check("with no notes, 8 s of passes are the OS's", found is None and count > 100_000, found or f"{count} writes")

# A pressure can interrupt what the display does with a volume, and its handling depends on the register that it finds. A
# run of pressures falls across the short time in which this can happen.
runs = [(0.05 + 0.0301 * i, [*controller_message("volume", 0, Settings()), CHANNEL_PRESSURE, *range(10)]) for i in range(200)]
found, count = difference(Scenario(factory_programs()[0], runs, 6.5))
check("with pressures which follow volumes, the writes are the OS's", found is None and count > 80_000,
      found or f"{count} writes")

wrong, total, ignored, externals = {}, 0, 0, set()
scenarios = int(sys.argv[1]) if len(sys.argv) > 1 else 40
for index in range(scenarios):
    scenario = varied(random_scenario(index), index)
    found, count = difference(scenario)
    total += count
    external = scenario.settings.external_controller
    externals.add(external)
    ignored += sum(message[0] & 0xf0 == CONTROLLER and message[1] not in (*PART_NUMBERS, external)
                   for _, message in scenario.messages)
    if found:
        wrong[index] = found
check("the write streams of random scenarios are the OS's, to the cycle", not wrong and total > 50_000 * scenarios,
      wrong or f"{total} writes in {scenarios} scenarios")
check("they have controllers which the OS ignores, and external controllers with numbers it uses",
      ignored > 10 * scenarios and externals & {*PART_NUMBERS} and externals & {*EDITING_NUMBERS},
      f"{ignored} ignored, external {sorted(externals)}")

print(f"{failures} failed")
sys.exit(failures > 0)
