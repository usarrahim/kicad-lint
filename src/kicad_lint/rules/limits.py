"""Rules that compare the circuit with the limits from the datasheets."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from ..circuit import Circuit, Element, Source
from ..finding import Problem, Severity
from ..kinds import Kind
from ..model import Net, Part, Pin
from ..names import clean, is_negative, rail_voltage
from ..parts import Level, PartData, data_for
from ..regulators import fixed_output
from ..values import parse_voltage, say_ohms, say_volts
from . import ERROR, INFO, WARNING, listed, rule


def _supplies(circuit: Circuit, part: Part) -> list[Pin]:
    """The supply pins of a part, one for each net."""
    inputs = next((r.inputs for r in circuit.regulators if r.part is part), ())
    pins = [pin for pin in inputs if not circuit.is_open(pin)] or circuit.supply_pins(part)
    return list({id(pin.net): pin for pin in reversed(pins)}.values())[::-1]


def _supply(circuit: Circuit, pin: Pin) -> Source | None:
    """The voltage between a supply pin and the lowest pin of the part."""
    source = circuit.source(pin.net)
    for other in pin.part.pins:
        if source and is_negative(other.name) and not circuit.is_ground(other.net):
            below = circuit.voltage(other.net)
            if below is None:
                return None
            volts = source.volts - below
            return Source(volts, f"{say_volts(volts)} in total")
    return source


def _outside(volts: float, exact: bool, limits: PartData) -> tuple[str, Severity, int] | None:
    """What is wrong with a supply voltage: text, severity and page of the datasheet."""
    if limits.supply_max and volts > limits.supply_max.volts:
        text = f"but the absolute maximum is {say_volts(limits.supply_max.volts)}"
        return text, ERROR, limits.supply_max.page
    if limits.supply and volts > 1.05 * limits.supply.high:
        text = f"but at most {say_volts(limits.supply.high)} is recommended"
        return text, WARNING, limits.supply.page
    if limits.supply and exact and volts < 0.95 * limits.supply.low:
        text = f"but at least {say_volts(limits.supply.low)} is needed"
        return text, WARNING, limits.supply.page
    return None


@rule("supply-voltage", "Supply voltage outside the limits of the part", ERROR)
def supply_voltage(circuit: Circuit) -> Iterator[Problem]:
    """A part gets more voltage at its supply pin than its datasheet allows, or too little.

    Above the absolute maximum it is an error, and outside the recommended range a warning. The
    voltages come from the names of the rails, and the limits from a table that gives the page of
    the datasheet for each of them. Parts that are not in the table are not checked.
    """
    found: dict[tuple[str, str, str, str, Severity, int], list[Pin]] = defaultdict(list)
    docs: dict[int, PartData] = {}
    for part in circuit.parts:
        data = data_for(part)
        if data is None:
            continue
        for pin in _supplies(circuit, part):
            source = _supply(circuit, pin)
            if not source or source.volts <= 0 or parse_voltage(pin.name) == source.volts:
                continue
            wrong = _outside(source.volts, source.exact, data.at(pin))
            if wrong:
                key = (data.doc, source.text, pin.name or pin.number, *wrong)
                found[key].append(pin)
                docs[id(pin)] = data
    for (_, gets, name, text, severity, page), pins in found.items():
        refs = list(dict.fromkeys(pin.part.ref for pin in pins))
        values = {pin.part.value for pin in pins}
        value = values.pop() if len(values) == 1 else pins[0].part.symbol_name
        yield Problem(
            f"{listed(refs)} ({value}) {'gets' if len(refs) == 1 else 'get'} {gets} at {name},"
            f" {text}.",
            tuple(pins),
            fix="Change the supply, or use a part that is made for this voltage.",
            severity=severity,
            evidence=docs[id(pins[0])].source(page),
        )


def _dividers(circuit: Circuit, net: Net) -> dict[int, tuple[Net, float]] | None:
    """The nets a feedback net reaches through resistors, with the resistance to each.

    Resistors in series add up and parallel ones count together. None if a value is missing.
    """
    paths: dict[int, tuple[Net, list[float]]] = {}
    for first in circuit.at(net, Kind.RESISTOR):
        ohms, here, last = first.value, first.other(net), first
        while ohms is not None and not circuit.is_rail(here):
            inner = [e for e in circuit.at(here) if e is not last and e.kind is not Kind.CAPACITOR]
            if len(inner) != 1 or inner[0].kind is not Kind.RESISTOR or len(circuit.pins(here)) > 3:
                break
            last = inner[0]
            here = last.other(here)
            ohms = None if last.value is None else ohms + last.value
        if ohms is None:
            return None
        paths.setdefault(id(here), (here, []))[1].append(ohms)
    return {
        key: (there, 1 / sum(1 / max(ohms, 0.001) for ohms in all_ohms))
        for key, (there, all_ohms) in paths.items()
    }


def _is_behind_diode(circuit: Circuit, net: Net) -> bool:
    """Whether the load of a rail sits behind a diode, which takes some of the voltage."""
    diodes = (e for e in circuit.at(net, Kind.DIODE) if e.oriented and e.a.net is net)
    users = (pin for pin in circuit.pins(net) if circuit.kind(pin.part) in (Kind.CHIP, Kind.MODULE))
    return any(not circuit.is_ground(e.b.net) for e in diodes) and not any(
        circuit.is_supply_pin(pin) for pin in users
    )


@rule("feedback-divider", "Feedback resistors set another voltage", ERROR)
def feedback_divider(circuit: Circuit) -> Iterator[Problem]:
    """The two resistors at the feedback pin do not give the voltage in the name of the rail.

    The rule knows the reference voltage of common converters from their datasheets and calculates
    the output. A difference of more than 8 % is a warning and of more than 15 % an error. It also
    finds the fixed version of a converter with a divider that belongs to the adjustable one.
    """
    for regulator in circuit.regulators:
        part, pin = regulator.part, regulator.feedback
        data = data_for(part)
        if data is None or data.ref is None or pin is None or len(regulator.outputs) != 1:
            continue
        output = regulator.outputs[0]
        names = {
            volts
            for member in circuit.tied(output)
            for name in (member.power_names or member.labels)
            if (volts := rail_voltage(name))
        }
        paths = _dividers(circuit, pin.net)
        if len(names) != 1 or not paths or len(paths) != 2:
            continue
        rails = {id(net) for net in circuit.tied(output)}
        above = [ohms for key, (_, ohms) in paths.items() if key in rails]
        below = [ohms for net, ohms in paths.values() if circuit.is_ground(net)]
        if len(above) != 1 or len(below) != 1:
            continue
        # The fixed versions compare the pin with their full output voltage. In "TPS61023 5V" the
        # voltage is no part of the name, only a note.
        fixed = fixed_output(part.value.split()[0]) if part.value.strip() else regulator.fixed
        wanted, ref = names.pop(), fixed or data.ref.volts
        if data.ref_to == "output":
            volts = ref * (1 + below[0] / above[0])
        else:
            volts = ref * (1 + above[0] / below[0])
        error = abs(volts - wanted) / abs(wanted)
        if error <= 0.08 or (0 < volts - wanted <= 1 and _is_behind_diode(circuit, output)):
            continue
        version = f" the fixed {say_volts(ref)} version" if fixed else ""
        yield Problem(
            f"{part.ref} ({part.value}) is{version} set to {say_volts(volts)} by its feedback "
            f"resistors, but the rail is called {output.title}. There are {say_ohms(above[0])} to "
            f"the output and {say_ohms(below[0])} to ground, the reference is {say_volts(ref)}.",
            (pin, output),
            fix="Correct one of the resistors, or the name of the rail.",
            severity=ERROR if error > 0.15 else WARNING,
            evidence=data.source(data.ref.page),
        )


@rule("regulator-headroom", "Input voltage too close to the output voltage", WARNING)
def regulator_headroom(circuit: Circuit) -> Iterator[Problem]:
    """The input of a linear regulator is too close to its output.

    A linear regulator needs a part of the voltage for itself, the dropout voltage. For old types
    such as the AMS1117 this is more than 1 V. With less, the output drops. The rule takes the
    dropout voltage at full load, so the regulator can still be fine with a small load.
    """
    for regulator in circuit.regulators:
        part = regulator.part
        data = data_for(part)
        if data is None or data.dropout is None or len(regulator.outputs) != 1:
            continue
        output = regulator.outputs[0]
        gives = circuit.voltage(output)
        source = next(filter(None, (circuit.source(pin.net) for pin in regulator.inputs)), None)
        if not gives or gives < 0 or source is None:
            continue
        if regulator.fixed and abs(regulator.fixed - gives) > 0.1:
            continue  # regulator-voltage reports this one
        needs, page = data.dropout
        if source.volts - gives >= needs - 0.01:
            continue
        yield Problem(
            f"{part.ref} ({part.value}) should make {say_volts(gives)}, but its input gets "
            f"{source.text}. It needs {say_volts(gives + needs)} for full load.",
            (regulator.inputs[0], output),
            fix="Feed it from a higher voltage, or use a regulator with a lower dropout.",
            severity=ERROR if source.volts <= gives else WARNING,
            evidence=data.source(page),
        )


def _own_supply(circuit: Circuit, part: Part) -> float | None:
    """The supply voltage that the signal pins of a part work with."""
    pins = [pin for pin in circuit.supply_pins(part) if circuit.source(pin.net)]
    pins = [pin for pin in pins if "IO" in clean(pin.name)] or pins
    volts = [source.volts for pin in pins if (source := circuit.source(pin.net))]
    return max(volts, default=None)


def _pin_limit(circuit: Circuit, pin: Pin, data: PartData) -> Level | None:
    """The absolute maximum of a signal pin."""
    if (
        pin.kind in ("power_in", "power_out", "no_connect", "free")
        or circuit.is_supply_pin(pin)
        or circuit.is_ground_pin(pin)
        or circuit.is_open(pin)
        or parse_voltage(pin.name)
    ):
        return None
    limits = data.at(pin)
    if limits.io_max or limits.io_over is None:
        return limits.io_max
    own = _own_supply(circuit, pin.part) or (data.supply.high if data.supply else None)
    return Level(own + limits.io_over.volts, limits.io_over.page) if own else None


def _pulled_to(circuit: Circuit, net: Net) -> tuple[float, float, Net] | None:
    """Where the resistors hold a net: volts, ohms to the highest rail, and that rail."""
    clamps = (Kind.ZENER, Kind.TVS, Kind.DIODE, Kind.TRANSISTOR)
    if circuit.is_rail(net) or circuit.at(net, *clamps):
        return None
    pulls = []
    for rail, ohms in circuit.pulls(net):
        source = circuit.source(rail)
        if source is None or not ohms:
            return None
        pulls.append((source.volts, ohms, rail))
    if not pulls:
        return None
    volts = sum(v / ohms for v, ohms, _ in pulls) / sum(1 / ohms for _, ohms, _ in pulls)
    _, ohms, rail = max(pulls, key=lambda pull: pull[0])
    return volts, ohms, rail


@rule("pin-voltage", "Signal pin held above its limit", WARNING)
def pin_voltage(circuit: Circuit) -> Iterator[Problem]:
    """A signal pin is tied or pulled up to a voltage above its absolute maximum.

    An example is a 3.3 V sensor on an I²C bus with pull-ups to 5 V. A direct connection is an
    error. Through a resistor it is a warning, because the resistor limits the current, and the
    chip often survives. The limits come from a table that gives the page of the datasheet for
    each of them.
    """
    for part in circuit.of_kind(Kind.CHIP, Kind.MODULE):
        data = data_for(part)
        if data is None:
            continue
        found: dict[tuple[int, bool], list[tuple[Pin, Net, Level]]] = defaultdict(list)
        for pin in part.pins:
            limit = _pin_limit(circuit, pin, data)
            if limit is None:
                continue
            tied, pulled = circuit.source(pin.net), _pulled_to(circuit, pin.net)
            if tied and tied.volts > limit.volts:
                found[id(pin.net), True].append((pin, pin.net, limit))
            elif pulled and pulled[0] > limit.volts and pulled[1] < 47e3:
                found[id(pulled[2]), False].append((pin, pulled[2], limit))
        for (_, direct), group in found.items():
            pins = [pin for pin, _, _ in group]
            _, rail, limit = group[0]
            source = circuit.source(rail)
            yield Problem(
                f"{part.ref} ({part.value}): {listed([pin.name or pin.number for pin in pins])} "
                f"{'is' if len(pins) == 1 else 'are'} {'tied' if direct else 'pulled up'} to "
                f"{rail.title} ({source.text if source else 'unknown'}), but the absolute maximum "
                f"there is {say_volts(limit.volts)}.",
                (*pins, rail),
                fix="Pull the pin up to the supply of the chip, or put a level shifter or a "
                "divider in between.",
                severity=ERROR if direct else WARNING,
                evidence=data.source(limit.page),
            )


# Chips whose outputs go up to their own supply voltage.
_FULL_SWING = re.compile(
    r"(?:SN|CD|MC|MM|TC|NL[VX]?)?74(?:HCT?|ACT?|AHCT?|VHCT?|LVC)(?:[123]G)?\d{2,4}"
    r"|(?:CD|HEF|HCF|MC1|TC)4\d{3}|HC-?SR04|CH340|MCP2551|TJA1050|MCP73831"
    r"|(?:MAX|SP|ST|SN75|LTC?|ADM|ISL)\d{0,3}485"
)
_OPEN_DRAIN_OR_SHIFTER = re.compile(r"74[A-Z]+(?:[123]G)?(?:0[35679]|38|\d?T\d+|4245)(?!\d)")


def _output_level(circuit: Circuit, part: Part) -> float | None:
    """The voltage of a high output: the supply of a chip that has only one."""
    supplies = {circuit.source(pin.net) for pin in circuit.supply_pins(part)}
    source = supplies.pop() if len(supplies) == 1 else None
    return source.volts if source else None


def _small(element: Element) -> bool:
    return element.kind is Kind.RESISTOR and (element.value or 1e9) <= 470


def _other_chips(circuit: Circuit, pin: Pin) -> list[Pin]:
    """Pins of other chips on the same line."""
    return [
        other
        for net in circuit.reach(pin.net, _small)
        for other in circuit.pins(net)
        if other.part is not pin.part and circuit.kind(other.part) in (Kind.CHIP, Kind.MODULE)
    ]


@rule("logic-level", "Logic levels do not fit together", WARNING)
def logic_level(circuit: Circuit) -> Iterator[Problem]:
    """An output goes higher than the next input takes, or not high enough for it.

    The first case is a warning, for example a 5 V output at a chip for 3.3 V. The second is an
    info, because it often works: a 3.3 V signal at a chip that runs from 5 V and asks for 3.5 V.
    """
    for part in circuit.of_kind(Kind.CHIP, Kind.MODULE):
        yield from _too_high(circuit, part)
        yield from _too_low(circuit, part)


def _too_high(circuit: Circuit, driver: Part) -> Iterator[Problem]:
    name = clean(driver.value if re.search(r"\d", driver.value) else driver.symbol_name)
    if not _FULL_SWING.match(name) or _OPEN_DRAIN_OR_SHIFTER.search(name):
        return
    level = _output_level(circuit, driver)
    for pin in driver.pins:
        is_output = pin.kind in ("output", "tri_state") or clean(pin.name) == "ECHO"
        if level is None or not is_output or circuit.is_rail(pin.net):
            continue
        nets = circuit.reach(pin.net, _small)
        if any(circuit.is_ground(rail) for net in nets for rail, _ in circuit.pulls(net)):
            continue  # a divider
        for other in _other_chips(circuit, pin):
            data = data_for(other.part)
            limit = _pin_limit(circuit, other, data) if data else None
            if data and limit and level > limit.volts:
                yield Problem(
                    f"{pin.label} of the {driver.value} goes up to {say_volts(level)}, but "
                    f"{other.label} takes at most {say_volts(limit.volts)}.",
                    (other, pin),
                    fix="Run the driver from the lower supply, or put a divider or a level "
                    "shifter in between.",
                    evidence=data.source(limit.page),
                )


def _too_low(circuit: Circuit, part: Part) -> Iterator[Problem]:
    data, supply = data_for(part), _own_supply(circuit, part)
    if data is None or data.input_high is None or supply is None:
        return
    needs = data.input_high.volts / data.input_high.supply * supply
    weak: dict[int, tuple[Part, float, list[Pin]]] = {}
    for pin in part.pins:
        if pin.kind != "input" or circuit.is_supply_pin(pin) or circuit.is_rail(pin.net):
            continue
        drivers = _other_chips(circuit, pin)
        if len({id(other.part) for other in drivers}) != 1 or drivers[0].kind == "input":
            continue
        driver = drivers[0].part
        level = _output_level(circuit, driver)
        if level is None or not 2.5 < level < needs:
            continue
        nets = circuit.reach(pin.net, _small)
        rails = [circuit.source(rail) for net in nets for rail, _ in circuit.pulls(net)]
        if not any(rail and rail.volts > level for rail in rails):
            weak.setdefault(id(driver), (driver, level, []))[2].append(pin)
    for driver, level, pins in weak.values():
        yield Problem(
            f"{part.ref} ({part.value}) runs from {say_volts(supply)} and needs {say_volts(needs)} "
            f"at {listed([pin.name or pin.number for pin in pins])} to read a one, but "
            f"{driver.ref} gives {say_volts(level)}.",
            tuple(pins),
            fix="It often works, but not always. Use an HCT type or a level shifter, or run the "
            "part from a lower voltage.",
            severity=INFO,
            evidence=data.source(data.input_high.page),
        )
