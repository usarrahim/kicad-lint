"""Rules about supply rails, grounds and regulators."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from ..circuit import Circuit
from ..finding import Problem
from ..kinds import Kind
from ..model import Net, Part, Pin
from ..names import clean, is_ground, rail_voltage
from ..regulators import fixed_output
from ..values import parse_voltage, say_volts
from . import ERROR, INFO, WARNING, listed, rule

_FEEDERS = (
    Kind.CONNECTOR,
    Kind.MODULE,
    Kind.BATTERY,
    Kind.SWITCH,
    Kind.JUMPER,
    Kind.TRANSISTOR,
    Kind.DIODE,
    Kind.ZENER,
    Kind.INDUCTOR,
    Kind.RELAY,
    Kind.TRANSFORMER,
    Kind.TEST_POINT,
    Kind.OPTOCOUPLER,
    Kind.THERMISTOR,
    Kind.POTENTIOMETER,
    Kind.MECHANICAL,
    Kind.OTHER,
)
_OUTPUT_NAME = re.compile(
    r"\+?-?V?O(?:UT)?(?:PUT)?_?\w{0,3}|SYS|VSYS|V?BATT?\+?|PMID|VBUS|V?REG\w*|LDO\w*|VDD_?SPI"
    r"|VCC_?OUT|\+?\d{1,2}(?:V\d?|\.\dV)|\w*OUT"
)
_SMART_LED = re.compile(r"WS28|SK68|SK98|APA10|NEOPIXEL|PL9823|XL-\d{4}RGBC", re.IGNORECASE)


def _feeds(circuit: Circuit, pin: Pin) -> bool:
    """Could current come out of this pin?"""
    kind = circuit.kind(pin.part)
    if kind in _FEEDERS:
        return True
    if kind is Kind.CHIP:
        if pin.kind in ("power_out", "output"):
            return True
        name = clean(pin.name)
        if _OUTPUT_NAME.fullmatch(name):
            return pin.kind != "power_in" or name.lstrip("+") not in ("5V", "3V3")
        return not (circuit.is_supply_pin(pin) or pin.kind in ("input", "power_in", "no_connect"))
    if kind is Kind.RESISTOR:
        value = circuit.value(pin.part)
        return value is None or value <= 10_000
    return False


@rule("no-supply", "Chip on a rail that nothing feeds", ERROR)
def no_supply(circuit: Circuit) -> Iterator[Problem]:
    """A chip takes its supply from a rail, but nothing on that rail can deliver it."""
    fed: dict[int, bool] = {}

    def is_fed(net: Net) -> bool:
        if id(net) not in fed:
            group = circuit.tied(net)
            answer = any(_feeds(circuit, pin) for member in group for pin in member.pins)
            fed.update((id(member), answer) for member in group)
        return fed[id(net)]

    hungry: dict[int, list[Pin]] = defaultdict(list)
    powered = 0
    for part in circuit.of_kind(Kind.CHIP):
        pins = [pin for pin in circuit.supply_pins(part) if not circuit.is_ground(pin.net)]
        others = [
            pin
            for pin in part.pins
            if (circuit.is_supply_pin(pin) or clean(pin.name) == "BIAS")
            and not circuit.is_open(pin)
        ]
        if any(is_fed(pin.net) for pin in (*pins, *others)):
            powered += 1
        elif pins:
            hungry[id(pins[0].net)].append(pins[0])
    if not powered:
        return  # a sheet of a larger design
    for users in hungry.values():
        net = users[0].net
        volts = circuit.voltage(net)
        twin = next(
            (
                other.title
                for other in circuit.design.nets
                if volts and other is not net and circuit.voltage(other) == volts and is_fed(other)
            ),
            None,
        )
        who = listed([pin.part.ref for pin in users])
        yield Problem(
            f"Nothing feeds {net.title}, the supply of {who}."
            + (f" There is also {twin}, which has a source." if twin else ""),
            (net, *users),
            fix=f"Connect {net.title} to {twin or 'its source'}.",
        )


@rule("shorted-rails", "Two rails drawn as one net", ERROR)
def shorted_rails(circuit: Circuit) -> Iterator[Problem]:
    """One net carries the names of two different rails."""
    for net in circuit.design.nets:
        names = circuit.shorted_names(net)
        if names:
            yield Problem(
                f"{listed(names)} are the same net.",
                (net,),
                fix="Find the wire or label that joins them and remove it.",
            )


@rule("swapped-supply", "Supply pin on ground or ground pin on a supply", ERROR)
def swapped_supply(circuit: Circuit) -> Iterator[Problem]:
    """The supply pin of a chip is on ground, or its ground pin is on a supply rail."""
    for part in circuit.of_kind(Kind.CHIP, Kind.MODULE):
        grounds = [pin for pin in part.pins if is_ground(pin.name) and not circuit.is_open(pin)]
        names = {clean(pin.name) for pin in part.pins}
        if {"GND", "VS", "VSS"} <= names:  # the motor drivers of ST call the logic supply VSS
            grounds = [pin for pin in grounds if clean(pin.name) != "VSS"]
        supplies = circuit.supply_pins(part)
        high = [p for p in grounds if circuit.is_supply(p.net) and not circuit.shorted_names(p.net)]
        low = [p for p in supplies if circuit.is_ground(p.net) and not circuit.shorted_names(p.net)]
        if high:
            pin = high[0]
            yield Problem(
                f"{pin.label} is a ground pin, but it is on {pin.net.title}.",
                (pin,),
                fix="Connect it to ground.",
            )
        if low and len(low) == len(supplies):
            pin = low[0]
            if high or not grounds or any(pin.net is ground.net for ground in grounds):
                yield Problem(
                    f"{pin.label} is a supply pin, but it is on {pin.net.title}.",
                    (pin,),
                    fix="Connect it to the supply rail of the chip.",
                )


@rule("regulator-voltage", "Fixed regulator on a rail with another voltage", ERROR)
def regulator_voltage(circuit: Circuit) -> Iterator[Problem]:
    """The part number of a fixed regulator says one voltage and the rail name another."""
    for regulator in circuit.regulators:
        if regulator.fixed is None or len(regulator.outputs) != 1:
            continue
        net = regulator.outputs[0]
        names = {
            name: volts
            for member in circuit.tied(net)
            for name in (member.power_names or member.labels)
            if (volts := rail_voltage(name))
        }
        if len(set(names.values())) != 1:
            continue
        name, volts = next(iter(names.items()))
        if abs(volts - regulator.fixed) <= 0.05 * abs(volts):
            continue
        part = regulator.part
        written = fixed_output(part.value) is not None
        close = abs(volts - regulator.fixed) <= 0.12 * abs(volts)
        yield Problem(
            f"{part.ref} ({part.value if written else part.symbol_name}) gives "
            f"{say_volts(regulator.fixed)}, but feeds {name}.",
            (part, net),
            fix=f"Use the {say_volts(volts)} version, or rename the rail.",
            severity=ERROR if written and not close else WARNING,
        )


# Converters in a case, with the capacitors inside.
_ENCAPSULATED = re.compile(r"TSRN?[_ -]?\d|R-?78|OKI-78|V78|K78|TMR|MEE|MEZ|NME|B0505|B\d{4}S|HLK")
# Regulators that are stable without any capacitor.
_CAPACITOR_FREE = re.compile(r"TLV733|TPS73[126]\d\d")
_LED_DRIVER = re.compile(r"led.?driver", re.IGNORECASE)


@rule("regulator-capacitors", "Regulator without an input or output capacitor", ERROR)
def regulator_capacitors(circuit: Circuit) -> Iterator[Problem]:
    """A regulator has no capacitor at its input or output."""
    for regulator in circuit.regulators:
        part = regulator.part
        if part.symbol.startswith("Converter_DCDC") or _ENCAPSULATED.match(part.value.upper()):
            continue
        if _CAPACITOR_FREE.match(part.value.upper()):
            continue
        lights = _LED_DRIVER.search(f"{part.symbol} {part.description}") or any(
            circuit.at(net, Kind.LED) for net in regulator.outputs
        )
        classic = re.search(r"7[89][LM]?\d\d|LM3[135]\d", part.value.upper()) is not None

        def bare(net: Net, part: Part = part) -> bool:
            return len(circuit.pins(net)) > 1 and not (
                circuit.shorted_names(net) or circuit.capacitors_to_ground(circuit.near(net), part)
            )

        for net in regulator.outputs:
            sensed = any(e.value and e.value < 100 for e in circuit.at(net, Kind.RESISTOR))
            if bare(net) and not (sensed and regulator.feedback) and not lights:  # current sources
                yield Problem(
                    f"No capacitor at the output of {part.ref} ({part.value}).",
                    (part, net),
                    fix="Add the output capacitor that its datasheet asks for, close to the pin.",
                    severity=WARNING if classic or regulator.fixed is None else ERROR,
                )
        for net in {id(pin.net): pin.net for pin in regulator.inputs}.values():
            if bare(net):
                yield Problem(
                    f"No capacitor at the input of {part.ref} ({part.value}).",
                    (part, net),
                    fix="Add the input capacitor that its datasheet asks for, close to the pin.",
                    severity=WARNING,
                )


@rule("missing-decoupling", "Chip without a decoupling capacitor", WARNING)
def missing_decoupling(circuit: Circuit) -> Iterator[Problem]:
    """No capacitor to ground on the supply net of a chip."""
    makers = {id(regulator.part) for regulator in circuit.regulators}
    bare: dict[int, list[Pin]] = defaultdict(list)
    for part in circuit.of_kind(Kind.CHIP):
        if id(part) in makers:
            continue
        if {"VIN", "VOUT"} <= {clean(pin.name).rstrip("12") for pin in part.pins}:
            continue  # load switches and ideal diodes sit in the supply line
        for pin in circuit.supply_pins(part):
            net = pin.net
            if circuit.is_ground(net) or circuit.shorted_names(net):
                continue
            if all(other.part is part for other in net.pins) and not all(
                circuit.is_supply_pin(other) for other in net.pins
            ):
                continue  # an unused bank of an FPGA
            if any(e.value and e.value < 1e-6 for e in circuit.at(net, Kind.INDUCTOR)):
                continue  # the output of a radio amplifier gets its supply through a coil
            group = circuit.tied(net)
            if circuit.capacitors_to_ground(group, part):
                continue
            if any(circuit.kind(p.part) is Kind.MODULE for member in group for p in member.pins):
                continue  # boards such as an Arduino bring their own capacitors
            bare[id(net)].append(pin)
    for pins in bare.values():
        users = list({id(pin.part): pin.part for pin in pins}.values())
        lights = all(_SMART_LED.search(f"{part.symbol_name} {part.value}") for part in users)
        who = listed([part.ref for part in users])
        yield Problem(
            f"No capacitor on {pins[0].net.title}, the supply of {who}.",
            (*pins,),
            fix="Place 100 nF from each supply pin to ground, right next to the pin.",
            severity=INFO if lights else None,
        )


_ISOLATED = re.compile(r"isolat|opto|\bpoe\b|power over ethernet")
_SIDE = re.compile(r"(?:GND|VSS)[_-]?(?:[12AB]|ISO|S|P|O|IN|OUT|I)$|ISO|^0V$|^[SP]GND$")
_FRAME = re.compile(r"SHIELD|CHASSIS|EARTH|SHELL|\bPE\b|CHGND|FGND|FRAME|CASE|RET|RTN|POE")


@rule("split-ground", "Two grounds that are never connected", ERROR)
def split_ground(circuit: Circuit) -> Iterator[Problem]:
    """A chip uses two grounds that are not connected anywhere."""
    group_of: dict[int, int] = {}
    for index, net in enumerate(circuit.design.nets):
        if id(net) in group_of or not circuit.is_ground(net):
            continue
        for member in circuit.reach(
            net,
            lambda e: (
                circuit.is_tie(e)
                or e.kind in (Kind.INDUCTOR, Kind.JUMPER, Kind.SWITCH)
                or (e.kind is Kind.RESISTOR and (e.value is None or e.value <= 100))
            ),
            stop_at_rails=False,
        ):
            group_of[id(member)] = index
    told = set()
    for part in circuit.of_kind(Kind.CHIP):
        if _ISOLATED.search(f"{part.description} {part.keywords}".lower()):
            continue
        pins: dict[int, Pin] = {}
        for pin in part.pins:
            # Lattice wants the ground of the PLL to be connected inside the chip only.
            if is_ground(pin.name) and "PLL" not in clean(pin.name) and id(pin.net) in group_of:
                pins.setdefault(group_of[id(pin.net)], pin)
        key = tuple(sorted(pins))
        if len(pins) < 2 or key in told:
            continue
        if any(
            _FRAME.search(clean(pin.net.title)) or _SIDE.search(clean(pin.name))
            for pin in pins.values()
        ):
            continue
        told.add(key)
        one, two, *_ = pins.values()
        yield Problem(
            f"{one.net.title} and {two.net.title} are never connected, but {part.ref} uses both.",
            (one, two),
            fix="Join them at one point, for example with a net tie.",
        )


@rule("wrong-rail", "Supply pin on a rail with another voltage", ERROR)
def wrong_rail(circuit: Circuit) -> Iterator[Problem]:
    """The name of a supply pin says one voltage and its rail has another."""
    for part in circuit.of_kind(Kind.CHIP, Kind.MODULE, Kind.CONNECTOR):
        for pin in part.pins:
            name = clean(pin.name)
            wanted = parse_voltage(name)
            volts = circuit.voltage(pin.net)
            if not wanted or not volts or "VPP" in name or "VCO" in name:
                continue
            if wanted * volts > 0 and abs(volts) <= 1.15 * abs(wanted):
                continue
            yield Problem(
                f"{pin.label} is meant for {say_volts(wanted)}, but it is on"
                f" {pin.net.title} ({say_volts(volts)}).",
                (pin,),
                fix=f"Connect it to a {say_volts(wanted)} rail.",
            )
