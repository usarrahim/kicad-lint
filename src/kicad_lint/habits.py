"""How other people connect the pins of common chips.

``research/build_habits.py`` counted this on open-source boards. ``data/habits.json`` holds, for
every pin on which nearly all authors agree, what they do and how many of them do it.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from functools import lru_cache
from importlib.resources import files

from .circuit import Circuit
from .kinds import Kind
from .model import Part, Pin
from .names import clean
from .parts import is_board, part_numbers

# The part number without package, voltage and temperature range.
_FAMILY = re.compile(
    r"(ESP32(?:-?[SCHP]\d+)?(?:-?(?:WROOM|WROVER|MINI|PICO))?)"
    r"|(?:(?:SN|CD|MC|MM|HD|DM|TC|M|U)(?=7[45]\w))?(\d*[A-Z]+\d+(?:[A-Z]+\d+)?)"
)

Habits = dict[str, dict[str, tuple[int, int]]]
"""Pin name -> what people do with it -> how many of how many authors."""


def family(part: Part) -> str | None:
    """The name under which the boards were counted: ``AMS1117-3.3`` -> ``AMS1117``."""
    if is_board(part):
        return None
    for name in part_numbers(part):
        match = _FAMILY.match(re.sub(r"[\s_]+", "-", name.strip().upper()))
        if match:
            found = (match[1] or match[2]).replace("-", "")
            if len(found) >= 4:
                return found
    return None


def pins_by_name(part: Part) -> dict[str, list[Pin]]:
    pins: dict[str, list[Pin]] = defaultdict(list)
    for pin in part.pins:
        if clean(pin.name):
            pins[clean(pin.name)].append(pin)
    return pins


def ways(circuit: Circuit, pin: Pin) -> set[str]:
    """How a pin is connected, in the words of the table."""
    net = pin.net
    if circuit.is_open(pin):
        return {"open"}
    if circuit.is_ground(net):
        return {"ground"}
    found = {"supply"} if circuit.is_supply(net) else set()
    for rail, _ in circuit.pulls(net):
        found.add("down" if circuit.is_ground(rail) else "up")
    if any(circuit.is_ground(e.other(net)) for e in circuit.at(net, Kind.CAPACITOR)):
        found.add("capacitor")
    return found


def in_use(circuit: Circuit, part: Part) -> bool:
    """False for parts that somebody has placed but not wired yet."""
    return sum(not circuit.is_open(pin) for pin in part.pins) >= 0.4 * len(part.pins)


@lru_cache(maxsize=1)
def table() -> dict[str, Habits]:
    text = files(__package__).joinpath("data", "habits.json").read_text(encoding="utf-8")
    chips: dict[str, Habits] = json.loads(text)["chips"]
    return chips
