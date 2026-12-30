"""Rules about transistors, and about symbols whose pin numbers do not fit the real part."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from .. import transistors
from ..circuit import Circuit
from ..finding import Problem
from ..kinds import Kind
from ..model import Net, Part, Pin
from ..names import clean
from ..values import say_volts
from . import ERROR, INFO, WARNING, listed, rule
from .discretes import chip_voltage, is_one_way, is_stiff

_WORDS = {
    "G": "gate",
    "S": "source",
    "D": "drain",
    "B": "base",
    "E": "emitter",
    "C": "collector",
}
# Footprints of the KiCad library in which pad 1 is the cathode. The older names are of KiCad 4.
_CATHODE_FIRST = re.compile(r"(?:Diodes?_(?:SMD|THT)|LEDs?(?:_(?:SMD|THT))?):.+")


@rule("wrong-pinout", "Symbol whose pin numbers do not fit the package", ERROR)
def wrong_pinout(circuit: Circuit) -> Iterator[Problem]:
    """The board will be made with two pins of the part swapped."""
    groups: dict[tuple[str, ...], list[tuple[Part, tuple[Pin, ...]]]] = defaultdict(list)
    for part in circuit.of_kind(Kind.TRANSISTOR):
        found = transistors.roles(part)
        usual = transistors.usual_order(part) if found else None
        if usual is None or {pin.number for pin in found.values()} != {"1", "2", "3"}:
            continue
        drawn = "".join(sorted(found, key=lambda role: found[role].number))
        real = dict(zip(usual[0], sorted(found.values(), key=lambda pin: pin.number), strict=True))
        if _is_turned(circuit, part, found) and not _is_turned(circuit, part, real):
            continue  # the wires are swapped as well, so the board comes out right
        if drawn != usual[0]:
            pins = tuple(found[a] for a, b in zip(drawn, usual[0], strict=True) if a != b)
            key = (part.value, part.symbol_name, part.footprint, drawn, *usual)
            groups[key].append((part, pins))
    for (value, _, footprint, drawn, usual_, source), members in groups.items():
        here, there = (", ".join(_WORDS[role] for role in order) for order in (drawn, usual_))
        yield Problem(
            f"{listed([part.ref for part, _ in members])} ({value}): pins 1, 2, 3 are {here} in the"
            f" symbol, but {there} in the package {footprint.partition(':')[2] or footprint}.",
            tuple(pin for _, pins in members for pin in pins),
            fix=f"Use a symbol with the order {usual_}, or check the datasheet of the part.",
            evidence=source,
            severity=ERROR if re.search(r"\d\d", value) else WARNING,
        )
    diodes: dict[tuple[str, str, str], list[Part]] = defaultdict(list)
    for part in circuit.of_kind(Kind.DIODE, Kind.ZENER, Kind.TVS, Kind.LED):
        names = {pin.number: clean(pin.name) for pin in part.pins}
        if (
            set(names) == {"1", "2"}
            and names["1"] in ("A", "ANODE", "+")
            and names["2"] in ("K", "C", "CATHODE", "-")
            and _CATHODE_FIRST.fullmatch(part.footprint)
            and is_one_way(part) is not False
        ):
            diodes[part.value, part.symbol_name, part.footprint].append(part)
    for (value, _, footprint), parts in diodes.items():
        yield Problem(
            f"{listed([part.ref for part in parts])} ({value}): pin 1 is the anode in the symbol,"
            f" but pad 1 of {footprint.partition(':')[2]} is the cathode.",
            tuple(pin for part in parts for pin in part.pins),
            fix="Use a symbol with the cathode on pin 1, like the ones in the library of KiCad.",
            evidence="footprints of the KiCad library",
            severity=ERROR if is_one_way(parts[0]) else WARNING,
        )


def _is_turned(circuit: Circuit, part: Part, found: dict[str, Pin]) -> bool:
    """Whether drain and source, or collector and emitter, are swapped."""
    low, high = found.get("S") or found["E"], found.get("D") or found["C"]
    if transistors.side(part) == "n":
        return circuit.is_ground(high.net) and not circuit.is_ground(low.net)
    if transistors.side(part) == "p":
        if circuit.is_ground(low.net):
            return not circuit.is_ground(high.net)
        # A P-channel MOSFET with its drain on the supply can be a protection against reversed
        # polarity, but not with a coil at its source.
        coil = bool(circuit.at(low.net, Kind.INDUCTOR))
        return coil and circuit.is_supply(high.net) and not circuit.is_supply(low.net)
    return False


@rule("reversed-transistor", "Transistor the wrong way round", ERROR)
def reversed_transistor(circuit: Circuit) -> Iterator[Problem]:
    """Drain and source, or collector and emitter, are swapped."""
    if any(circuit.is_negative(net) for net in circuit.design.nets):
        return  # below ground this is the right way round
    groups: dict[tuple[str, int], list[tuple[Pin, Pin]]] = defaultdict(list)
    for part in circuit.of_kind(Kind.TRANSISTOR):
        found = transistors.roles(part)
        if not found or not _is_turned(circuit, part, found):
            continue
        usual = transistors.usual_order(part)
        order = "".join(sorted(found, key=lambda role: found[role].number))
        if usual and usual[0] != order:
            continue  # wrong-pinout has looked at it
        control = found.get("G") or found["B"]
        low, high = found.get("S") or found["E"], found.get("D") or found["C"]
        others = [pin.part for pin in circuit.pins(low.net) if pin.part is not part]
        driven = any(circuit.kind(pin.part) is Kind.CHIP for pin in circuit.pins(control.net))
        pulled_down = any(circuit.is_ground(end) for end, _ in circuit.pulls(control.net))
        if (
            circuit.is_open(low)
            or all(circuit.kind(other) is Kind.TRANSISTOR for other in others)  # back to back
            or not (driven or pulled_down)  # protection against reversed polarity
        ):
            continue
        groups[part.value, id(high.net)].append((high, low))
    for (value, _), pairs in groups.items():
        high, low = pairs[0]
        fet = clean(high.name).startswith("D")
        upper, lower = ("drain", "source") if fet else ("collector", "emitter")
        ends = listed(list(dict.fromkeys(pin.net.title for _, pin in pairs)))
        yield Problem(
            f"{listed([pin.part.ref for pin, _ in pairs])} ({value}): the {upper} is on"
            f" {high.net.title} and the {lower} on {ends}. "
            + (
                "The diode inside the transistor conducts all the time."
                if fet
                else "It hardly switches this way round."
            ),
            tuple(pin for pair in pairs for pin in pair),
            fix=f"Swap the {upper} and the {lower}.",
        )


_NAMES = {
    "nmos": "an N-channel MOSFET",
    "pmos": "a P-channel MOSFET",
    "npn": "an NPN transistor",
    "pnp": "a PNP transistor",
}


@rule("wrong-transistor", "Transistor type and symbol disagree", ERROR)
def wrong_transistor(circuit: Circuit) -> Iterator[Problem]:
    """The value names an N type and the symbol is a P type, or the other way round."""
    for part in circuit.of_kind(Kind.TRANSISTOR):
        known, drawn = transistors.by_name(part), transistors.symbol_side(part)
        found = transistors.roles(part)
        if known is None or not found:
            continue
        real = "n" if known.type in ("nmos", "npn") else "p"
        fet = known.type.endswith("mos")
        if (drawn and drawn != real) or fet != ("G" in found):
            yield Problem(
                f"{part.ref}: {part.value} is {_NAMES[known.type]}, but its symbol"
                f" {part.symbol_name} is another type.",
                (part,),
                fix="Correct the value or the symbol.",
                evidence=known.source(1),
            )


def _gate_drivers(circuit: Circuit, gate: Pin) -> Iterator[tuple[Pin, float]]:
    """The outputs that drive a gate, and the voltage they reach."""
    for net in circuit.line(gate.net):
        for pin in circuit.pins(net):
            if (
                circuit.kind(pin.part) is Kind.CHIP
                and is_stiff(pin.part)
                and pin.kind in ("output", "bidirectional", "tri_state")
            ):
                volts = chip_voltage(circuit, pin.part)
                if volts:
                    yield pin, volts


@rule("gate-drive", "Gate voltage too low for the MOSFET", WARNING)
def gate_drive(circuit: Circuit) -> Iterator[Problem]:
    """The voltage at the gate is not enough to switch the transistor on."""
    groups: dict[tuple[str, float, str], list[Pin]] = defaultdict(list)
    for part in circuit.of_kind(Kind.TRANSISTOR):
        known, found = transistors.data(part), transistors.roles(part)
        if known is None or known.threshold is None or "G" not in found:
            continue
        gate, source = found["G"], found["S"]
        if known.type == "nmos" and circuit.is_ground(source.net):
            driver = next(_gate_drivers(circuit, gate), None)
            if driver and not _pulled_up(circuit, gate.net):
                groups[part.value, driver[1], f"{driver[0].part.ref} drives the gate"].append(gate)
        elif known.type == "pmos":
            volts = circuit.voltage(source.net)
            if volts:
                groups[part.value, volts, f"The source is on {source.net.title}"].append(gate)
    for (value, volts, why), gates in groups.items():
        known = transistors.data(gates[0].part)
        assert known is not None
        assert known.threshold is not None
        refs = f"{listed([gate.part.ref for gate in gates])} ({value})"
        if volts <= known.threshold.volts:
            yield Problem(
                f"{refs} may stay off. {why}, so the gate gets {say_volts(volts)} at most, and the"
                f" threshold can be {say_volts(known.threshold.volts)}.",
                tuple(gates),
                fix="Use a logic-level MOSFET, or a gate driver.",
                evidence=known.source(known.threshold.page),
            )
        elif known.drive and volts < 0.95 * known.drive.volts:
            yield Problem(
                f"{refs} may not switch on fully. {why}, so the gate gets {say_volts(volts)} at"
                f" most. The on-resistance is only given for {say_volts(known.drive.volts)} and"
                " more.",
                tuple(gates),
                fix="Use a MOSFET with an on-resistance given for this voltage.",
                severity=INFO,
                evidence=known.source(known.drive.page),
            )


def _pulled_up(circuit: Circuit, net: Net) -> bool:
    return any(not circuit.is_ground(end) for end, _ in circuit.pulls(net))
