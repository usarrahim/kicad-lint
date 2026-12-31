"""Rules about LEDs, diodes, transistors and capacitors."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from ..circuit import Circuit, Element
from ..finding import Problem
from ..kinds import Kind
from ..model import Net, Part, Pin
from ..names import clean, is_supply
from ..parts import part_numbers
from ..values import say_volts
from . import ERROR, WARNING, listed, rule

# Chips whose outputs do not limit the current: controllers, logic, timers, comparators.
_STIFF = re.compile(
    r"^(?:MCU_|74|4xxx|Timer|Comparator|Interface_Expansion|RF_Module|CPLD|FPGA)"
    r"|(?:^|:)(?:STM32|AT(?:MEGA|TINY|SAM|XMEGA)|ESP|RP2\d{3}|PIC\d|NRF5|SAMD|CH32|CH55|GD32|MSP430"
    r"|(?:SN)?74|CD4\d|HEF4|NE55|LM393|LM339|TLC55|PCF857|MCP23|TCA9|TP40|MCP738|LTC405|TP50)",
    re.IGNORECASE,
)


def is_stiff(part: Part) -> bool:
    return any(_STIFF.search(text) for text in (part.symbol, part.symbol_name, part.value))


def _carries(circuit: Circuit, element: Element) -> bool:
    """Lets the LED current through without limiting it."""
    return element.kind in (
        Kind.LED,
        Kind.DIODE,
        Kind.SWITCH,
        Kind.JUMPER,
        Kind.INDUCTOR,
        Kind.TEST_POINT,
    ) or circuit.is_tie(element)


@rule("led-resistor", "LED without a series resistor", ERROR)
def led_resistor(circuit: Circuit) -> Iterator[Problem]:
    """Nothing limits the current through an LED.

    The rule follows the current from the LED to both sides, through diodes, switches and coils.
    Between a supply and ground it is an error. It is a warning if a controller or a transistor
    switches the LED: a controller pin limits the current a little, but often above what it is
    made for. LED drivers and chips that the rule does not know are left out.
    """
    told: set[int] = set()
    for led in circuit.elements:
        if led.kind is not Kind.LED or led.shorted or id(led.part) in told:
            continue
        high = _source(circuit, led.a.net, led)
        low = _source(circuit, led.b.net, led)
        if not led.oriented or high is None or low is None:
            continue
        ends = (high[0], low[0])
        if ends[0] == "GND" or ends[1] == "rail" or ends == ("transistor", "transistor"):
            continue
        if (circuit.voltage(high[1]) or 5) < 2:
            continue  # less than the LED itself needs
        told.add(id(led.part))
        yield Problem(
            f"Nothing limits the current through {led.part.ref}, between {led.a.net.title}"
            f" and {led.b.net.title}.",
            (led.part, led.a.net, led.b.net),
            fix="Add a series resistor, for example 1 kΩ for an indicator LED.",
            severity=ERROR if ends == ("rail", "GND") else WARNING,
        )


def _source(circuit: Circuit, start: Net, led: Element) -> tuple[str, Net] | None:
    """What drives one end of an LED. None if something may limit the current there."""
    net, came_from = start, led
    for _ in range(20):
        if circuit.is_ground(net):
            return "GND", net
        if circuit.is_supply(net):
            return "rail", net
        pins = [
            pin
            for pin in circuit.pins(net)
            if pin.part is not came_from.part
            and circuit.kind(pin.part) not in (Kind.TEST_POINT, Kind.CAPACITOR)
        ]
        if len(pins) != 1:
            return None
        part = pins[0].part
        kind = circuit.kind(part)
        if kind is Kind.TRANSISTOR and clean(pins[0].name) in ("C", "D"):
            foot = _pin(part, "E", "S")
            if foot and not circuit.is_rail(foot.net) and circuit.at(foot.net, Kind.RESISTOR):
                return None  # a current source
            return "transistor", net
        if kind is Kind.CHIP and is_stiff(part) and pins[0].kind != "input":
            return "chip", net
        onward = [e for e in circuit.at(net) if e.part is part and _carries(circuit, e)]
        if len(onward) != 1:
            return None
        net, came_from = onward[0].other(net), onward[0]
    return None


@rule("reversed-polarity", "Part connected the wrong way round", ERROR)
def reversed_polarity(circuit: Circuit) -> Iterator[Problem]:
    """A polarised capacitor, a diode or an LED is turned round.

    A reversed electrolytic capacitor can burst, a reversed protection diode shorts the supply,
    and a reversed LED stays dark. The rule reports an LED with its anode on ground or its cathode
    on a supply, if nothing at the other end can go beyond that.

    At a converter, the diode of a step-down type points from ground to the switch pin, and the
    diode of a step-up type from the switch pin to the output.

    Diodes for both directions, such as the SMAJ12CA, are left out. If the type of a protection
    diode is unknown, it is a warning. The symbols of KiCad's library for one-way protection diodes
    do not name the cathode. It is pin 1.
    """
    dark: dict[tuple[str, int], dict[int, tuple[Element, Pin]]] = defaultdict(dict)
    switches = _switches(circuit)
    has_minus = any(circuit.is_negative(net) for net in circuit.design.nets)
    for e in circuit.elements:
        if e.shorted:
            continue
        if e.kind is Kind.CAPACITOR and _POLARISED.search(e.part.symbol_name):
            if _CERAMIC.search(e.part.footprint):
                continue  # wrong symbol, but nothing happens
            plus, minus = _capacitor_ends(e)
            if plus is None or minus is None:
                continue
            volts = circuit.voltage(plus.net), circuit.voltage(minus.net)
            if (None not in volts and volts[0] < volts[1]) or (  # type: ignore[operator]
                circuit.is_ground(plus.net) and _is_positive(circuit, minus.net)
            ):
                yield Problem(
                    f"{e.part.ref} is a polarised capacitor with + on {plus.net.title} and"
                    f" - on {minus.net.title}.",
                    (e.part, plus.net, minus.net),
                    fix="Turn it round.",
                )
        elif e.kind in (Kind.DIODE, Kind.LED) and "photo" in e.part.value.lower():
            continue  # a photodiode works in reverse
        elif e.kind in (Kind.DIODE, Kind.ZENER, Kind.TVS):
            one_way = is_one_way(e.part)
            ends = _diode_ends(e)
            if one_way is False or ends is None:
                continue
            anode, cathode = ends[0].net, ends[1].net
            start, _ = switches.get(id(anode), (None, False))
            end, is_step_up = switches.get(id(cathode), (None, False))
            if circuit.is_ground(cathode) and (
                start
                or _is_positive(circuit, anode)
                or (one_way and not has_minus and _is_guarded(circuit, e, anode))
            ):
                ground = "ground" if cathode.name.startswith("Net-(") else cathode.title
                yield Problem(
                    f"{e.part.ref} conducts from {start.label if start else anode.title}"
                    f" straight to {ground}.",
                    (e.part, anode, cathode),
                    fix="Turn it round.",
                    severity=ERROR if one_way else WARNING,
                )
            elif end and is_step_up and not circuit.is_ground(anode):
                yield Problem(
                    f"{e.part.ref} lets nothing through to {anode.title}: its cathode is on"
                    f" {end.label}, the switch pin of the converter.",
                    (e.part, anode, cathode),
                    fix="Turn it round.",
                )
        elif e.kind is Kind.LED and e.oriented:
            high, low = _pulled(circuit, e.a.net, e), _pulled(circuit, e.b.net, e)
            if high and low and circuit.is_ground(high) and not circuit.is_ground(low):
                at_input = _is_at_the_input(circuit, e)
                yield Problem(
                    f"{e.part.ref} never lights: its anode goes to ground and its cathode to a"
                    " supply."
                    + (" That is fine if it warns of a reversed input." if at_input else ""),
                    (e.part, e.a.net, e.b.net),
                    fix="Turn it round.",
                    severity=WARNING if at_input else None,
                )
            elif why := _is_dark(circuit, e, high, low):
                rail, pin = why
                dark[rail, id(pin.part)].setdefault(id(e.part), (e, pin))
    for (rail, _), found in dark.items():
        yield _dark_leds(
            rail, [led.part for led, _ in found.values()], [p for _, p in found.values()]
        )


def _diode_ends(e: Element) -> tuple[Pin, Pin] | None:
    """Anode and cathode of a diode, None if nothing tells which is which."""
    if e.oriented:
        return e.a, e.b
    pins = {pin.number: pin for pin in e.part.pins}
    from_kicad = e.part.symbol.startswith("Diode:") or re.search(r":D_", e.part.footprint)
    if from_kicad and pins.keys() == {"1", "2"} and _is_guard(e.part) and is_one_way(e.part):
        return pins["2"], pins["1"]
    return None


def _is_guarded(circuit: Circuit, e: Element, net: Net) -> bool:
    """Whether a Zener or a protection diode is there to limit the voltage of a net."""
    return (e.kind is Kind.ZENER or _is_guard(e.part)) and any(
        circuit.kind(pin.part) not in _DIODES for pin in circuit.pins(net)
    )


_DIODES = (Kind.DIODE, Kind.ZENER, Kind.TVS)


def _switches(circuit: Circuit) -> dict[int, tuple[Pin, bool]]:
    """The nets at the switch pin of a converter, and whether its coil comes from the input."""
    found = {}
    for regulator in circuit.regulators:
        if regulator.switch is None:
            continue
        inputs = {id(net) for pin in regulator.inputs for net in circuit.near(pin.net)}
        for net in circuit.tied(regulator.switch.net):
            coils = circuit.at(net, Kind.INDUCTOR)
            found[id(net)] = regulator.switch, any(id(e.other(net)) in inputs for e in coils)
    return found


def _dark_leds(rail: str, leds: list[Part], pins: list[Pin]) -> Problem:
    """LEDs that never light, all at the same chip."""
    if len(leds) == 1:
        text = f"{leds[0].ref} never lights: its "
        text += f"cathode is on {rail}" if rail else "anode is on ground"
        text += f", and {pins[0].label} is"
    else:
        text = f"{listed([led.ref for led in leds])} never light: their "
        text += f"cathodes are on {rail}" if rail else "anodes are on ground"
        names = listed([f"pin {pin.number} ({pin.name})" for pin in pins])
        text += f", and {pins[0].part.ref} {names} are"
    return Problem(
        f"{text} never {'above' if rail else 'below'} that.",
        (*leds, *pins),
        fix="Turn it round." if len(leds) == 1 else "Turn them round.",
    )


def _is_dark(
    circuit: Circuit, led: Element, high: Net | None, low: Net | None
) -> tuple[str, Pin] | None:
    """The pin of a chip that can never light this LED.

    With the name of the rail at the cathode, or an empty text if the anode is on ground.
    """
    if any(circuit.shorted_names(net) for net in (led.a.net, led.b.net, high, low) if net):
        return None
    if high and not low and circuit.is_ground(high):
        pin = _driver(circuit, led.b.net, led, None)
        if pin and not any(circuit.is_negative(net) for net in circuit.design.nets):
            return "", pin
    if low and not high and not circuit.is_ground(low):
        pin = _driver(circuit, led.a.net, led, low)
        if pin:
            return low.title, pin
    return None


def _driver(circuit: Circuit, start: Net, led: Element, rail: Net | None) -> Pin | None:
    """The output that drives one end of an LED, if nothing brings that end above ``rail``.

    Without a rail the question is whether something brings it below ground.
    """
    volts = circuit.voltage(rail) if rail else None
    same = {id(net) for net in circuit.tied(rail)} if rail else set()

    def fits(net: Net) -> bool:
        if rail is None or id(net) in same or circuit.is_ground(net):
            return True
        here = circuit.voltage(net)
        return here is not None and volts is not None and here <= volts

    found, nets = None, [start]
    for net in nets:  # grows on the way
        others = [pin for pin in circuit.pins(net) if pin.part is not led.part]
        output = next((pin for pin in others if _is_output(circuit, pin)), None)
        if output:
            supplies = [pin.net for pin in circuit.supply_pins(output.part)]
            if _IS_3V3.search(_text(output.part)):  # the 5 V pin of these boards is for USB
                supplies = [net for net in supplies if circuit.voltage(net) != 5]
            if output.name.startswith("-") or not all(map(fits, supplies)):
                return None
            found = found or output
            continue  # nothing else can bring this net beyond the supply of the chip
        for pin in others:
            kind = circuit.kind(pin.part)
            if kind is Kind.RESISTOR:
                end = next(e for e in circuit.at(net, kind) if e.part is pin.part).other(net)
                if not circuit.is_rail(end):
                    nets += [end] if end not in nets else []
                elif not fits(end):
                    return None
            elif kind in (Kind.TRANSISTOR, Kind.OPTOCOUPLER) and _is_low_side(circuit, pin):
                found = found or pin
            elif kind not in (Kind.CAPACITOR, Kind.TEST_POINT):
                return None
    return found


# Controller boards whose pins work with 3.3 V.
_IS_3V3 = re.compile(
    r"ESP|PICO|RP2|STM32|XIAO|TEENSY|NRF5|PILL|NODEMCU|WEMOS|D1.?MINI", re.IGNORECASE
)


def _is_output(circuit: Circuit, pin: Pin) -> bool:
    kinds = ("output", "bidirectional", "tri_state")
    return circuit.kind(pin.part) in (Kind.CHIP, Kind.MODULE) and pin.kind in kinds


def _is_low_side(circuit: Circuit, pin: Pin) -> bool:
    """The upper end of a transistor whose lower end is on ground."""
    foot = _pin(pin.part, "E", "S", "EMITTER", "SOURCE")
    upper = foot is not None and foot is not pin and clean(pin.name)[:1] in ("C", "D")
    return upper and foot is not None and circuit.is_ground(foot.net)


def _is_at_the_input(circuit: Circuit, led: Element) -> bool:
    """Whether an LED sits between the pins of a connector and does not see the chips."""
    rails = [next((rail for rail, _ in circuit.pulls(net)), net) for net in (led.a.net, led.b.net)]
    plugged = all(
        any(circuit.kind(pin.part) in (Kind.CONNECTOR, Kind.BATTERY) for pin in circuit.pins(rail))
        for rail in rails
    )
    return plugged and not any(
        circuit.kind(pin.part) is Kind.CHIP and circuit.is_supply_pin(pin)
        for rail in rails
        for pin in circuit.pins(rail)
    )


# Protection diodes that conduct in both directions. Many people draw them with the usual symbol.
_BOTH_WAYS = re.compile(
    r"^\w*\d(?:[.V]\d+)?CA(?!P)|^ESD\d?[A-Z]*?[579]B|^PESD\d+\w*?\dB|^PESD\dCAN|^SD\d\dC|^TPD\dE\w*?B\d"
    r"|^CDSO\w+-T\d+L?C|^L?ESD\w*?\d(?:\.\d)?CA?T|^ESD[34]\dB?1|\bBI(?:DI\w*|-DI\w*)?\b"
)
_ONE_WAY = re.compile(
    r"^(?:SM(?:[ABCF]|[ABCD]J|DJ|\d+T)|P[46]KE|P[46]SM[ABJ]|1\.5(?:KE|SMC)|T?P?SM[ABC]|5KP)"
    r"J?\d+(?:[.V]\d+)?A"
    r"|^ESD5Z|^ESD9[LX]|^PESD\d+\w*?\dU|^TPD\dE\w*?U\d"
)


def is_one_way(part: Part) -> bool | None:
    """Whether a diode conducts in one direction only. None for a TVS diode of an unknown type."""
    names = [clean(name) for name in part_numbers(part)]
    if any(_BOTH_WAYS.search(name) for name in names) or _BOTH_WAYS.search(clean(part.description)):
        return False
    if not _is_guard(part) or "UNIDIRECTIONAL" in clean(part.description):
        return True
    return True if any(_ONE_WAY.search(name) for name in names) else None


def _is_guard(part: Part) -> bool:
    """A diode that protects against high voltages."""
    return bool(_GUARD.search(clean(f"{part.symbol} {part.value} {part.description}")))


_GUARD = re.compile(r"TVS|ESD|TRANSIL|TRANSIENT|SUPPRESSOR|:?SM[ABCDF]+J\d|SMF\d|P[46]KE|P6SM|TPSM")


def _is_positive(circuit: Circuit, net: Net) -> bool:
    """A rail that is positive for sure, not just the output of some converter."""
    volts = circuit.voltage(net)
    if volts is not None:
        return volts > 0
    return circuit.is_supply(net) and any(is_supply(name) for name in net.power_names | net.labels)


_POLARISED = re.compile(
    r"^(?:C_Polarized|CP\d?(?:_|$)|CP$|CP1|C_Tantal|CPOL|C_Elec)", re.IGNORECASE
)


_CERAMIC = re.compile(r"(?:^|:)C_(?:0201|0402|0603|0805|1206|1210)")


def _capacitor_ends(e: Element) -> tuple[Pin | None, Pin | None]:
    pins = sorted((e.a, e.b), key=lambda pin: pin.number)
    named = {clean(pin.name): pin for pin in pins}
    if "+" in named or "-" in named:
        plus = named.get("+") or next(pin for pin in pins if pin is not named["-"])
        return plus, next(pin for pin in pins if pin is not plus)
    if [pin.number for pin in pins] == ["1", "2"]:
        return pins[0], pins[1]
    return None, None


def _pulled(circuit: Circuit, start: Net, led: Element) -> Net | None:
    """Ground or the positive rail, if this net leads only there, directly or through a resistor."""

    def is_end(net: Net) -> bool:
        return circuit.is_ground(net) or _is_positive(circuit, net)

    if is_end(start):
        return start
    others = [pin for pin in circuit.pins(start) if pin.part is not led.part]
    if len(others) != 1 or circuit.kind(others[0].part) is not Kind.RESISTOR:
        return None
    resistor = next(iter(circuit.at(start, Kind.RESISTOR)), None)
    end = resistor.other(start) if resistor else None
    return end if end and is_end(end) else None


_BRIDGE_VALUES = re.compile(r"^(?:0R?|0 ?(?:OHM|Ω)|R0|DNP|NC|NM|NF|N/A)", re.IGNORECASE)


_TWO_PINS = (
    *(Kind.RESISTOR, Kind.CAPACITOR, Kind.INDUCTOR, Kind.FERRITE, Kind.FUSE, Kind.CRYSTAL),
    *(Kind.DIODE, Kind.LED, Kind.ZENER, Kind.TVS, Kind.SWITCH, Kind.SPEAKER),
)


@rule("shorted-part", "Part with both pins on one net", WARNING)
def shorted_part(circuit: Circuit) -> Iterator[Problem]:
    """Both pins of a part are on the same net, so it does nothing.

    Mostly a wire runs through the symbol, or both ends have the same label. Resistors of 0 Ω are
    left out.
    """
    found: dict[int, list[str]] = {}
    where: dict[int, tuple[Net, Element]] = {}
    for e in circuit.elements:
        if e.shorted and e.kind in _TWO_PINS and len(e.part.pins) == 2 and not circuit.is_open(e.a):
            if e.kind is Kind.RESISTOR and (not e.value or _BRIDGE_VALUES.match(e.part.value)):
                continue
            found.setdefault(id(e.a.net), []).append(e.part.ref)
            where[id(e.a.net)] = (e.a.net, e)
    for key, refs in found.items():
        net, e = where[key]
        verb = "has both pins" if len(refs) == 1 else "have both pins"
        yield Problem(
            f"{listed(refs)} {verb} on {net.title}, so {'it does' if len(refs) == 1 else 'they do'}"
            " nothing.",
            (e.part, net),
            fix="Look for a wire that runs through the symbol or a wrong label.",
        )


def _pin(part: Part, *names: str) -> Pin | None:
    return next((pin for pin in part.pins if clean(pin.name) in names), None)


_RESISTOR_INSIDE = re.compile(
    r"DTC|DTA|PDT[AC]|UMH|MUN\d|BCR\d|FJV|KRC|KRA|digital|R1R2|prebias", re.IGNORECASE
)


@rule("base-resistor", "Transistor base driven without a resistor", WARNING)
def base_resistor(circuit: Circuit) -> Iterator[Problem]:
    """A logic output drives the base of a bipolar transistor directly.

    Between base and emitter the transistor is a diode, so the output has to deliver all the
    current it can. A resistor of about 1 kΩ limits it. Transistors with resistors inside, such as
    the DTC and MUN types, are left out.
    """
    for part in circuit.of_kind(Kind.TRANSISTOR):
        base, emitter = _pin(part, "B", "BASE"), _pin(part, "E", "EMITTER")
        if base is None or emitter is None or len(part.pins) > 4:
            continue
        if _RESISTOR_INSIDE.search(_text(part)):
            continue
        if not circuit.is_rail(emitter.net) or circuit.is_rail(base.net):
            continue
        others = [pin for pin in circuit.pins(base.net) if pin.part is not part]
        drivers = [
            pin
            for pin in others
            if circuit.kind(pin.part) is Kind.CHIP
            and is_stiff(pin.part)
            and pin.kind in ("output", "bidirectional", "tri_state")
        ]
        if drivers and not circuit.at(base.net, Kind.RESISTOR) and len(others) == len(drivers):
            yield Problem(
                f"{drivers[0].label} drives the base of {part.ref} without a resistor.",
                (base, drivers[0]),
                fix="Put a resistor of about 1 kΩ in front of the base.",
            )


def _text(part: Part) -> str:
    return f"{part.symbol_name} {part.value} {part.description}"


_COIL = re.compile(r"A[12]|.*COIL.*")
_CONTACT = re.compile(r"COM\d?|N[OC]\d?|[1-9][124]")
_CLAMPS = (Kind.DIODE, Kind.ZENER, Kind.TVS, Kind.LED)


def _is_clamped(circuit: Circuit, part: Part) -> bool:
    """Whether a diode joins two pins of a relay, so one of them is at the coil."""
    own = {id(net) for pin in part.pins for net in circuit.tied(pin.net)}
    return any(
        id(e.other(net)) in own
        for pin in part.pins
        for net in circuit.tied(pin.net)
        for e in circuit.at(net, *_CLAMPS)
    )


@rule("flyback-diode", "Coil switched without a flyback diode", WARNING)
def flyback_diode(circuit: Circuit) -> Iterator[Problem]:
    """A transistor switches a relay or a motor, and no diode takes over the current when it turns
    off.

    The current in a coil cannot stop at once. It drives the voltage at the transistor up until
    something gives way, and that is often the transistor. A diode across the coil lets the
    current fade away.
    """
    for part in circuit.of_kind(Kind.RELAY, Kind.MOTOR):
        if circuit.kind(part) is Kind.RELAY and _is_clamped(circuit, part):
            continue
        coil = [p for p in part.pins if any(_COIL.fullmatch(clean(t)) for t in (p.name, p.number))]
        for pin in coil or part.pins:
            net = pin.net
            if circuit.is_rail(net) or _CONTACT.fullmatch(clean(pin.name) or pin.number):
                continue
            switches = [
                other
                for other in circuit.pins(net)
                if circuit.kind(other.part) is Kind.TRANSISTOR
                and clean(other.name) in ("C", "D", "COLLECTOR", "DRAIN")
            ]
            fed = any(circuit.is_supply(p.net) for p in part.pins)
            if not switches or not fed:
                continue
            if any(circuit.at(n, *_CLAMPS) for n in circuit.tied(net)):
                continue
            if any(
                circuit.kind(p.part) in (Kind.PROTECTION, Kind.VARISTOR) for p in circuit.pins(net)
            ):
                continue
            if sum(1 for p in circuit.pins(net) if circuit.kind(p.part) is Kind.TRANSISTOR) > 1:
                continue  # a bridge
            yield Problem(
                f"{switches[0].part.ref} switches {part.ref}, but no diode is across the coil.",
                (part, switches[0]),
                fix="Put a diode across the coil, cathode to the supply.",
            )
            break


_P_CHANNEL = re.compile(
    r"PMOS|P[-_ ]?CHANNEL|P[-_ ]?MOS|P[-_ ]?FET|^AO340[17]|^AO341\d|^SI230[15]|^BSS84|^DMP\d"
    r"|^IRLML(?:640[12]|9301|2244)"
    r"|^FDN3[0-9]{2}P|^NDS\d*P|^AO44\d{2}P|^IRF9\d|^IRF5305|^IRF49|^FQP\d+P",
    re.IGNORECASE,
)


@rule("high-side-gate", "P-channel switch that never turns off", WARNING)
def high_side_gate(circuit: Circuit) -> Iterator[Problem]:
    """A controller drives the gate of a P-channel MOSFET whose source is on a higher voltage.

    Such a transistor is off only while its gate is close to the voltage of its source. An output
    of 3.3 V cannot lift the gate to 5 V or 12 V, so the load stays on.

    An example from a forum, with an ESP32 and a load at 5 V:
    https://forum.arduino.cc/t/ndp6020p-always-on-for-high-side-5v-switch-using-3v3-gpio/1166665
    """
    for part in circuit.of_kind(Kind.TRANSISTOR):
        if len({pin.number for pin in part.pins}) > 5:
            continue
        gate, source = _pin(part, "G", "GATE"), _pin(part, "S", "SOURCE")
        if gate is None or source is None:
            continue
        if not any(_P_CHANNEL.search(t) for t in (part.symbol_name, part.value, part.description)):
            continue
        volts = circuit.voltage(source.net)
        if volts is None or circuit.is_rail(gate.net):
            continue
        for net in circuit.line(gate.net):
            for pin in circuit.pins(net):
                if circuit.kind(pin.part) is not Kind.CHIP or pin.kind not in (
                    "output",
                    "bidirectional",
                    "tri_state",
                ):
                    continue
                supply = chip_voltage(circuit, pin.part)
                if supply is None or not is_stiff(pin.part) or volts - supply < 1.2:
                    continue
                yield Problem(
                    f"{part.ref} cannot turn off: its source is on {source.net.title}"
                    f" ({say_volts(volts)}), but {pin.label} pulls the gate up to"
                    f" {say_volts(supply)} only.",
                    (part, gate, pin),
                    fix="Drive the gate through an N-channel transistor and pull it up to the"
                    " source.",
                    severity=ERROR if volts - supply > 3 else WARNING,
                )
                break
            else:
                continue
            break


def chip_voltage(circuit: Circuit, part: Part) -> float | None:
    """The highest supply voltage of a chip, if all its supplies are known."""
    volts = [circuit.voltage(pin.net) for pin in circuit.supply_pins(part)]
    known = [v for v in volts if v]
    return max(known) if known and len(known) == len(volts) else None


@rule("capacitor-rating", "Capacitor rated below its rail", ERROR)
def capacitor_rating(circuit: Circuit) -> Iterator[Problem]:
    """The voltage written on a capacitor is lower than the voltage across it.

    The rating comes from the value, such as `10u/6.3V`, or from a field with "voltage" in its
    name.
    """
    for e in circuit.elements:
        if e.kind is not Kind.CAPACITOR or e.shorted:
            continue
        rating = circuit.rating(e.part)
        if not rating:
            continue
        a, b = circuit.voltage(e.a.net), circuit.voltage(e.b.net)
        if a is None or b is None or abs(a - b) <= rating:
            continue
        yield Problem(
            f"{e.part.ref} is rated for {say_volts(rating)}, but has {say_volts(abs(a - b))}"
            " across it.",
            (e.part, e.a.net, e.b.net),
            fix="Use a capacitor with a rating of at least 1.5 times the voltage.",
        )


_TVS = re.compile(
    r"^(?:SM[ABCF]J|SMDJ|SMF|SMBJ|5KP|SMAJ|1\.5SMC?J)(\d+(?:\.\d+)?)[AC]?", re.IGNORECASE
)


@rule("tvs-voltage", "TVS diode that conducts all the time", ERROR)
def tvs_voltage(circuit: Circuit) -> Iterator[Problem]:
    """A TVS diode has a stand-off voltage below the rail that it protects.

    It then conducts all the time and not only during a surge. The rule reads the voltage from
    part numbers such as SMAJ5.0A, SMBJ12A and SMF24A.
    """
    for part in circuit.of_kind(Kind.TVS, Kind.ZENER, Kind.DIODE):
        match = _TVS.match(clean(part.value)) or _TVS.match(clean(part.symbol_name))
        if not match or len(part.pins) != 2:
            continue
        limit = float(match[1])
        volts = [circuit.voltage(pin.net) for pin in part.pins]
        if None in volts:
            continue
        across = abs((volts[0] or 0) - (volts[1] or 0))
        if across > 1.05 * limit:
            yield Problem(
                f"{part.ref} ({part.value}) stands off {say_volts(limit)}, but it is on a"
                f" {say_volts(across)} rail.",
                (part, *(pin.net for pin in part.pins)),
                fix=f"Use a type with a stand-off voltage above {say_volts(across)}.",
            )
