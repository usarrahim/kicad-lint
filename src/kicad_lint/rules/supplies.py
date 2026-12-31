"""Rules about supply rails, grounds and regulators."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from difflib import SequenceMatcher

from ..circuit import Circuit, Element, is_ground_pin
from ..finding import Problem, Severity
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
    r"\+?-?V?O(?:UT)?(?:PUT)?_?\w{0,3}|SYS|VSYS|V?BATT?\+?|PMID|VBUS|V?REG\w*|V?LDO\w*|VDD_?SPI"
    r"|VCC_?(?:OUT|RF)|\+?\d{1,2}(?:V\d?|\.\dV)|\w*OUT"
    r"|SRX"  # fuel gauges pass the battery current through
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
        if value is None or value <= 1000:
            return True
        # Most resistors with more ohms are pull-ups. Some filter the supply of a small chip.
        others = [other.net for other in pin.part.pins if other.net is not pin.net]
        return value <= 10_000 and any(_brings_power(circuit, net) for net in others)
    return False


def _brings_power(circuit: Circuit, net: Net) -> bool:
    return circuit.is_supply(net) or any(
        pin.kind == "power_out" or circuit.kind(pin.part) in (Kind.DIODE, Kind.BATTERY)
        for pin in circuit.pins(net)
    )


# The input of a regulator inside a chip. The pins VDD, DVDD or GVDD of such a chip are outputs.
_INNER_INPUT = re.compile(r"V?REG_?IN|P(?:VDD|VCC)\d?|VM[AB]?|VMOT|(?:CHG|DC|AC|USB)_?IN")
_CONVERTER_PIN = re.compile(r"SW|LX|PH|PHASE|BST|BOOT")


def _is_powered_by(pin: Pin) -> bool:
    """Other pins through which a chip can get its power."""
    name = clean(pin.name)
    names = {clean(other.name) for other in pin.part.pins}
    if name == "IN":
        return any(_CONVERTER_PIN.fullmatch(other) for other in names)
    if name in ("VBUS", "VBUS_IN"):  # a USB-C controller. Other chips only measure here.
        return "CC1" in names and not any(_INNER_INPUT.fullmatch(other) for other in names)
    return re.fullmatch(r"BIAS|V?BATT?", name) is not None


@rule("no-supply", "Chip on a rail that nothing feeds", ERROR)
def no_supply(circuit: Circuit) -> Iterator[Problem]:
    """A chip takes its supply from a rail, but nothing on that rail can deliver it.

    Often the rail has two names, such as `3V3` at the regulator and `+3.3V` at the chip. KiCad
    then makes two nets of it. Another cause is a capacitor in series with the supply pin, where
    it should sit between the pin and ground.

    Everything that could bring current counts as a source: connectors, modules, outputs, diodes,
    switches, coils and resistors up to 1 kΩ. If no chip of a schematic has a source, it is a part
    of a larger design, and the rule says nothing.
    """
    feeders: dict[int, list[Pin]] = {}

    def is_fed(net: Net, user: Part | None = None) -> bool:
        if id(net) not in feeders:
            group = circuit.tied(net)
            found = [pin for member in group for pin in member.pins if _feeds(circuit, pin)]
            feeders.update((id(member), found) for member in group)
        # The battery pin of a charger is a source, but no chip feeds its own supply pins.
        return any(pin.part is not user or pin.kind != "power_in" for pin in feeders[id(net)])

    hungry: dict[int, list[Pin]] = defaultdict(list)
    powered = 0
    for part in circuit.of_kind(Kind.CHIP):
        pins = [pin for pin in circuit.supply_pins(part) if not circuit.is_ground(pin.net)]
        wired = [pin for pin in part.pins if not circuit.is_open(pin)]
        inner = [pin for pin in wired if _INNER_INPUT.fullmatch(clean(pin.name))]
        others = [pin for pin in wired if circuit.is_supply_pin(pin) or _is_powered_by(pin)]
        if any(is_fed(pin.net, part) for pin in (*pins, *inner, *others)):
            powered += 1
        elif pins:
            pin = next(iter(inner), pins[0])
            hungry[id(pin.net)].append(pin)
    if not powered:
        return  # a sheet of a larger design
    for users in hungry.values():
        net = users[0].net
        text = f"Nothing feeds {net.title}, the supply of {listed([p.part.ref for p in users])}."
        fix = f"Connect {net.title} to its source."
        twin = _twin(circuit, net, is_fed)
        blocked = next(
            (e for e in circuit.at(net, Kind.CAPACITOR) if circuit.is_supply(e.other(net))), None
        )
        if blocked:
            rail = blocked.other(net).title
            text += f" Only {blocked.part.ref} leads to {rail}, and no direct current gets through."
            fix = (
                f"Connect {users[0].label} to {rail}, and {blocked.part.ref} from there to ground."
            )
        elif twin:
            text += f" There is also {twin}, which has a source."
            fix = f"Connect {net.title} to {twin}."
        yield Problem(text, (net, *users), fix=fix)


def _twin(circuit: Circuit, net: Net, is_fed: Callable[[Net], bool]) -> str | None:
    """A rail with a source, the same voltage and a similar name: 3V3 and +3.3V."""
    volts = circuit.voltage(net)
    name = _last(net.title)
    twins = [
        (SequenceMatcher(None, name, text).ratio(), text, other)
        for other in circuit.design.nets
        if volts and other is not net
        for text in sorted(other.power_names | other.labels)
        if rail_voltage(text) == volts and is_fed(other)
    ]
    if not twins:
        return None
    _, text, twin = max(twins, key=lambda found: found[0])
    return twin.title if _last(twin.title) == text else text


def _last(title: str) -> str:
    """The name of a net without its sheet."""
    return title.rpartition("/")[2]


@rule("shorted-rails", "Two rails drawn as one net", ERROR)
def shorted_rails(circuit: Circuit) -> Iterator[Problem]:
    """One net carries the names of two rails, so the board connects them.

    Mostly a wire runs through a pin or touches two power symbols. The rule compares only names
    that cannot mean the same thing: a supply and a ground, or two different voltages.
    """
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
    """The supply pin of a chip is on ground, or its ground pin is on a supply rail.

    Most chips do not survive this. Look for a mirrored symbol, or for a wire that ends one pin
    too high or too low. The rule goes by the names of the pins, so it also finds symbols with a
    wrong pin name. It looks at chips, modules and ESD protection arrays.
    """
    # A negative regulator can make a positive voltage: its output is on ground then.
    lifted = {
        id(regulator.part)
        for regulator in circuit.regulators
        if any(circuit.is_ground(net) for net in regulator.outputs)
    }
    for part in circuit.of_kind(Kind.PROTECTION):
        if len({pin.name for pin in part.pins if not is_ground(pin.name)}) < 2:
            continue  # a single diode can sit between two signals
        for pin in part.pins:
            if (
                is_ground(pin.name)
                and not circuit.is_open(pin)
                and not circuit.is_ground(pin.net)
                and not circuit.is_negative(pin.net)
            ):
                yield Problem(
                    f"{pin.label} is a ground pin, but it is on {pin.net.title}.",
                    (pin,),
                    fix="Connect it to ground.",
                )
                break
    for part in circuit.of_kind(Kind.CHIP, Kind.MODULE):
        if id(part) in lifted:
            continue
        grounds = [pin for pin in part.pins if is_ground_pin(pin) and not circuit.is_open(pin)]
        supplies = circuit.supply_pins(part)
        high = [p for p in grounds if circuit.is_supply(p.net) and not circuit.shorted_names(p.net)]
        low = [p for p in supplies if circuit.is_ground(p.net) and not circuit.shorted_names(p.net)]
        if len(low) < len(supplies):
            low = []
        if high and low:
            yield Problem(
                f"{part.ref} is connected the wrong way round: pin {high[0].number}"
                f" ({high[0].name}) is on {high[0].net.title}, and pin {low[0].number}"
                f" ({low[0].name}) on {low[0].net.title}.",
                (high[0], low[0]),
                fix="Swap the supply and the ground.",
            )
        elif high:
            pin = high[0]
            yield Problem(
                f"{pin.label} is a ground pin, but it is on {pin.net.title}.",
                (pin,),
                fix="Connect it to ground.",
            )
        elif low and (not grounds or any(low[0].net is ground.net for ground in grounds)):
            pin = low[0]
            yield Problem(
                f"{pin.label} is a supply pin, but it is on {pin.net.title}.",
                (pin,),
                fix="Connect it to the supply rail of the chip.",
            )


@rule("regulator-voltage", "Fixed regulator on a rail with another voltage", ERROR)
def regulator_voltage(circuit: Circuit) -> Iterator[Problem]:
    """The part number of a fixed regulator says one voltage and the name of its output rail
    another.

    An AMS1117-5.0 that feeds `+3V3` puts 5 V on every chip of that rail. It is only a warning if
    the voltage stands in the name of the symbol and not in the value, or if the two voltages are
    close.
    """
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
    """A regulator has no capacitor at its input or output.

    Many linear regulators start to oscillate without the output capacitor, and a switching
    regulator needs both. A missing input capacitor is a warning, and so is a missing output
    capacitor at old types such as the 7805.

    A capacitor behind a coil, a switch or a few ohms counts too. The rule leaves out converters
    with the capacitors inside, and types that are stable without any, such as the TPS732 and
    TLV733P.
    """
    found: dict[tuple[str, int, Severity], tuple[Net, list[Part]]] = {}

    def note(side: str, net: Net, severity: Severity, part: Part) -> None:
        found.setdefault((side, id(net), severity), (net, []))[1].append(part)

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
                note("output", net, WARNING if classic or regulator.fixed is None else ERROR, part)
        for net in {id(pin.net): pin.net for pin in regulator.inputs}.values():
            if bare(net):
                note("input", net, WARNING, part)
    for (side, _, severity), (net, parts) in found.items():
        values = {part.value for part in parts}
        who = listed([part.ref for part in parts])
        name = f" ({values.pop()})" if len(values) == 1 else ""
        yield Problem(
            f"No capacitor at the {side} of {who}{name}.",
            (*parts, net),
            fix=f"Add the {side} capacitor that the datasheet asks for, close to the pin.",
            severity=severity,
        )


# The CMOS timer needs no capacitor. Source: ICM7555/ICM7556 datasheet, 19-0481 Rev 3, page 8
_NO_CAPACITOR = re.compile(r"ICM755[56]")


def _is_pulled_down(circuit: Circuit, pin: Pin) -> bool:
    """A supply pin that is not used: only a resistor holds it on ground."""
    kinds = (Kind.RESISTOR, Kind.TEST_POINT)
    others = [other for other in circuit.pins(pin.net) if other.part is not pin.part]
    return any(
        circuit.is_ground(e.other(pin.net)) for e in circuit.at(pin.net, Kind.RESISTOR)
    ) and all(circuit.kind(other.part) in kinds for other in others)


# Symbols for a simulation. People use pspice:CAP and the like also for real boards.
_IDEAL_SOURCE = re.compile(r"[VI](?:DC|SIN|PULSE|EXP|PWL|AM|SFFM|TRNOISE|TRRANDOM|SOURCE)")


@rule("missing-decoupling", "Chip without a decoupling capacitor", WARNING)
def missing_decoupling(circuit: Circuit) -> Iterator[Problem]:
    """No capacitor to ground on the supply net of a chip.

    A chip takes its current in short pulses, and the wires to the regulator are too long to
    deliver them. Without a capacitor next to the chip its supply dips, and it can reset or send
    wrong data.

    The rule asks for one capacitor on the whole net and not for one at each pin, so it finds only
    chips without any. A capacitor on the other side of a jumper counts too. Rails with a module on
    them and fewer than ten chips are left out, because modules bring their own capacitors. For
    LEDs with a controller inside, such as the WS2812B, it is an info.
    """
    if any(_IDEAL_SOURCE.fullmatch(part.symbol_name) for part in circuit.parts):
        return  # a simulation

    def passes(element: Element) -> bool:
        """The capacitor may also sit in front of a jumper."""
        return circuit.is_tie(element) or element.kind is Kind.JUMPER

    makers = {id(regulator.part) for regulator in circuit.regulators}
    bare: dict[int, list[Pin]] = defaultdict(list)
    for part in circuit.of_kind(Kind.CHIP):
        if id(part) in makers or _NO_CAPACITOR.match(clean(part.value)):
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
            if _is_pulled_down(circuit, pin):
                continue
            group = circuit.reach(net, passes, stop_at_rails=False)
            if circuit.capacitors_to_ground(group, part):
                continue
            parts = {id(p.part): p.part for member in group for p in member.pins}
            chips = sum(1 for other in parts.values() if circuit.kind(other) is Kind.CHIP)
            if chips < 10 and any(circuit.kind(p) is Kind.MODULE for p in parts.values()):
                continue  # boards such as an Arduino bring their own capacitors
            bare[id(net)].append(pin)
    groups: dict[tuple[int, ...], list[list[Pin]]] = defaultdict(list)
    for pins in bare.values():
        groups[tuple(dict.fromkeys(id(pin.part) for pin in pins))].append(pins)
    for rails in groups.values():
        users = list({id(pin.part): pin.part for pin in rails[0]}.values())
        lights = all(_SMART_LED.search(f"{part.symbol_name} {part.value}") for part in users)
        nets = listed([pins[0].net.title for pins in rails])
        role = "the supply" if len(rails) == 1 else "supplies"
        yield Problem(
            f"No capacitor from {nets}, {role} of {listed([p.ref for p in users])}, to ground.",
            tuple(pin for pins in rails for pin in pins),
            fix="Place 100 nF from each supply pin to ground, right next to the pin.",
            severity=INFO if lights else None,
        )


_ISOLATED = re.compile(r"isolat|opto|\bpoe\b|power over ethernet")
# PD_GND is the anode of a photodiode.
_SIDE = re.compile(r"(?:GND|VSS)[_-]?(?:[12AB]|ISO|S|P|O|IN|OUT|I)$|ISO|^0V$|^(?:S|P|PD_)GND$")
_FRAME = re.compile(r"SHIELD|CHASSIS|EARTH|SHELL|\bPE\b|CHGND|FGND|FRAME|CASE|RET|RTN|POE|ISO")


def _joins_grounds(circuit: Circuit, element: Element) -> bool:
    return (
        circuit.is_tie(element)
        or element.kind in (Kind.INDUCTOR, Kind.JUMPER, Kind.SWITCH)
        or (element.kind is Kind.RESISTOR and (element.value is None or element.value <= 100))
    )


def _ground_groups(circuit: Circuit) -> Callable[[Net], int]:
    """Gives grounds that are connected somewhere the same number."""
    parent: dict[int, int] = {}

    def group(net: Net | int) -> int:
        key = net if isinstance(net, int) else id(net)
        while parent.setdefault(key, key) != key:
            key = parent[key]
        return key

    for part in circuit.design.parts:
        if circuit.kind(part) is Kind.MODULE:  # joins its ground pins
            nets = [pin.net for pin in part.pins if circuit.is_ground(pin.net)]
        else:  # parts that are not fitted show that somebody has thought of it
            nets = []
            for element in circuit.split(part):
                if _joins_grounds(circuit, element):
                    parent[group(element.a.net)] = group(element.b.net)
        for net in nets[1:]:
            parent[group(net)] = group(nets[0])
    return group


@rule("split-ground", "Two grounds that are never connected", WARNING)
def split_ground(circuit: Circuit) -> Iterator[Problem]:
    """A chip uses two grounds, such as `GND` and `AGND`, and nothing connects them.

    The current of one side then has no way back, or takes it through the chip. Two grounds have
    to meet at one point of the board, for example in a net tie, a 0 Ω resistor or a ferrite bead.
    The rule leaves out isolated chips, shields and the grounds behind an isolation barrier.
    """
    group = _ground_groups(circuit)
    told = set()
    for part in circuit.of_kind(Kind.CHIP):
        if _ISOLATED.search(f"{part.description} {part.keywords}".lower()):
            continue
        pins: dict[int, Pin] = {}
        for pin in part.pins:
            name = clean(pin.name)
            # Lattice wants the ground of the PLL to be connected inside the chip only. A slash
            # means that the pin can be something else.
            if is_ground_pin(pin) and circuit.is_ground(pin.net) and not re.search(r"PLL|/", name):
                pins.setdefault(group(pin.net), pin)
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
    """The name of a supply pin says one voltage, and its rail has a higher one or the other sign.

    An example is a pin called `VDD_3V3` on `+5V`. A rail with less than the pin asks for is not
    reported, because many chips allow it.
    """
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
