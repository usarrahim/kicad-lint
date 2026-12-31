"""Rules that compare the circuit with what other people do."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from .. import habits
from ..circuit import Circuit
from ..finding import Problem
from ..kinds import Kind
from ..model import Pin
from . import INFO, WARNING, listed, rule

# Pins that also work the other way. The reset and debug pins of common controllers have pull-ups
# inside, and without a crystal its pins are free for other things.
_FREE = {
    "connected": re.compile(r"NRST|RUN|SWDIO|SWCLK|RESET/P[A-G]\d"),
    "capacitor": re.compile(r"NRST|P[CDFH](?:[01]|1[45])(?:/.*)?|OSC\w*"),
}

# What people do -> what is different here, and the words for what the others do.
_TEXT = {
    "connected": ("{pins} {is_are} open", "connect {it}"),
    "ground": ("{pins} {is_are} on a supply", "connect {it} to ground"),
    "supply": ("{pins} {is_are} on ground", "connect {it} to a supply"),
    "down": ("{pins} {has_have} no resistor to ground", "put one there"),
    "up": ("{pins} {has_have} no pull-up resistor", "put one there"),
    "capacitor": ("{pins} {has_have} no capacitor to ground", "put one there"),
}


def _differs(way: str, here: set[str]) -> bool:
    """Whether a pin breaks a habit. Every pin breaks at most one."""
    if "open" in here:
        return way == "connected"
    return {
        "connected": False,
        "ground": "supply" in here,
        "supply": "ground" in here and "supply" not in here,
        "down": not here & {"down", "ground"},
        "up": not here & {"up", "supply"},
        "capacitor": "capacitor" not in here,
    }[way]


def _is_elsewhere(circuit: Circuit, way: str, pin: Pin) -> bool:
    """Whether the resistor may be behind another part, such as an analog switch."""
    kinds = (Kind.CHIP, Kind.MODULE, Kind.CONNECTOR, Kind.TRANSISTOR, Kind.SWITCH)
    return way == "down" and any(
        other.part is not pin.part and circuit.kind(other.part) in kinds
        for other in circuit.pins(pin.net)
    )


def _is_unpowered(circuit: Circuit, way: str, pins: list[Pin]) -> bool:
    """An open supply or ground pin."""
    return way == "connected" and any(
        circuit.is_supply_pin(pin) or circuit.is_ground_pin(pin) for pin in pins
    )


@rule("unusual-pin", "Pin connected differently from other boards", INFO)
def unusual_pin(circuit: Circuit) -> Iterator[Problem]:
    """Nearly everybody else connects this pin of the chip in another way.

    The rule compares the board with open-source boards that use the same chip. It speaks up if at
    least nine authors have used the pin and at least 93 % of them did the same. This is a reason
    to look into the datasheet and no proof of a mistake. A supply pin that is open or on ground
    is a warning, everything else is an info.
    """
    for part in circuit.of_kind(Kind.CHIP, Kind.PROTECTION):
        name = habits.family(part)
        known = habits.table().get(name or "")
        if known is None or not habits.in_use(circuit, part):
            continue
        found: dict[str, list[tuple[Pin, int, int]]] = defaultdict(list)
        for pin_name, pins in habits.pins_by_name(part).items():
            now = set().union(*(habits.ways(circuit, pin) for pin in pins))
            if circuit.kind(part) is Kind.PROTECTION and "open" in now:
                continue  # one half of the array is enough, and it works without its supply
            for way, (yes, count) in known.get(pin_name, {}).items():
                if way in _FREE and _FREE[way].fullmatch(pin_name):
                    continue
                if _differs(way, now):
                    first = next((pin for pin in pins if circuit.is_open(pin)), pins[0])
                    if _is_elsewhere(circuit, way, first):
                        break
                    found[way].append((first, yes, count))
                    break
        if sum(map(len, found.values())) > 4:
            continue  # a part that is not finished yet, or another chip with this name
        for way, group in found.items():
            pins = [pin for pin, _, _ in group]
            _, yes, count = min(group, key=lambda item: item[1] / item[2])
            one = len(pins) == 1
            here, others = (
                text.format(
                    pins=listed([f"pin {pin.number} ({pin.name})" for pin in pins]),
                    is_are="is" if one else "are",
                    has_have="has" if one else "have",
                    it="it" if one else "them",
                )
                for text in _TEXT[way]
            )
            yield Problem(
                f"{part.ref} ({part.value}): {here}. {yes} of {count} other authors {others}.",
                tuple(pins),
                fix="Look the pin up in the datasheet.",
                severity=WARNING if way == "supply" or _is_unpowered(circuit, way, pins) else INFO,
                evidence=f"open-source boards of {count} authors with this chip",
            )
