"""Rules about switching regulators."""

from __future__ import annotations

import re
from collections.abc import Iterator

from ..circuit import Circuit, Element
from ..finding import Problem
from ..kinds import Kind
from ..model import Pin
from ..names import clean
from ..parts import data_for
from . import ERROR, rule

_BOOT = re.compile(r"BST|BOOT|BS|CB|CBOOT|VBST|BOOST|BTST|C_?BST|VBOOT|BOOT_?1")
_SWITCH = re.compile(r"(?:SW|LX|PH|PHASE|SWITCH|VSW|SW_?NODE)_?[1-3]?")


def _is_small(element: Element) -> bool:
    return element.kind is Kind.RESISTOR and (element.value or 0) <= 100


@rule("bootstrap-capacitor", "Converter without a bootstrap capacitor", ERROR)
def bootstrap_capacitor(circuit: Circuit) -> Iterator[Problem]:
    """A step-down converter has no capacitor from its BOOT pin to its SW pin.

    The upper transistor inside needs a gate voltage above the input voltage, and this capacitor
    delivers it. Types with the capacitor inside are left out.
    """
    for part in circuit.of_kind(Kind.CHIP):
        boots = [pin for pin in part.pins if _BOOT.fullmatch(clean(pin.name))]
        switches = [pin for pin in part.pins if _SWITCH.fullmatch(clean(pin.name))]
        if len(boots) != 1 or not switches or all(circuit.is_open(pin) for pin in switches):
            continue
        boot = boots[0]
        if part.value.upper().startswith("LMQ") or _POWER_MODULE.match(clean(part.value)):
            continue  # the capacitor is inside
        targets = {
            id(net)
            for pin in switches
            for net in (*circuit.reach(pin.net, _is_small, False), *circuit.joined(pin.net))
        }
        near = circuit.reach(boot.net, _is_small, False)
        if any(id(e.other(n)) in targets for n in near for e in circuit.at(n, Kind.CAPACITOR)):
            continue
        if any(id(n) in targets for n in near):
            continue
        yield Problem(
            f"{boot.label} has no capacitor to {switches[0].label}.",
            (boot, switches[0]),
            fix="Connect 100 nF between the two pins, as the datasheet shows.",
        )


@rule("missing-inductor", "Converter without an inductor", ERROR)
def missing_inductor(circuit: Circuit) -> Iterator[Problem]:
    """The switch pin of a converter leads to no inductor.

    Converters with the inductor inside are left out, and so are converters whose input is not
    wired yet.
    """
    for regulator in circuit.regulators:
        part = regulator.part
        switches = [
            pin
            for pin in part.pins
            if _SWITCH.fullmatch(clean(pin.name)) and pin.kind not in ("input", "no_connect")
        ]
        if not switches or regulator.switch is not None or _POWER_MODULE.match(clean(part.value)):
            continue
        if all(circuit.is_open(pin) for pin in regulator.inputs):
            continue  # not wired yet
        nets = [net for switch in switches for net in circuit.joined(switch.net)]
        if any(_is_magnetic(circuit, pin) for net in nets for pin in net.pins):
            continue
        yield Problem(
            f"{switches[0].label} is a switch output, but no inductor is connected to it.",
            (switches[0],),
            fix="Add the inductor from the datasheet.",
        )


# Converters with the inductor inside.
_POWER_MODULE = re.compile(r"TPSM|LMZ|TPS82|MPM\d|LTM\d|MIC45|MIC33|MAXM|MYMGK|XCL2|LXDC")


def _is_magnetic(circuit: Circuit, pin: Pin) -> bool:
    """An inductor, or something that could be or lead to one."""
    kinds = (Kind.INDUCTOR, Kind.TRANSFORMER, Kind.FERRITE, Kind.TRANSISTOR, Kind.CONNECTOR)
    two_pins = len(pin.part.pins) == 2 and circuit.kind(pin.part) in (Kind.CHIP, Kind.OTHER)
    return circuit.kind(pin.part) in kinds or pin.part.ref.startswith("L") or two_pins


@rule("catch-diode", "Converter without its diode", ERROR)
def catch_diode(circuit: Circuit) -> Iterator[Problem]:
    """A converter with only one transistor inside has no diode at its switch pin.

    When the transistor turns off, the current of the inductor has to go through this diode.
    Without it the voltage at the pin jumps far beyond the supply or below ground. Many newer
    types have a second transistor for this. The rule knows from the datasheet which type a
    converter is.
    """
    for regulator in circuit.regulators:
        part, switch = regulator.part, regulator.switch
        data = data_for(part)
        if data is None or data.diode is None or switch is None or circuit.is_open(switch):
            continue
        if not any(
            circuit.kind(pin.part) in (Kind.DIODE, Kind.ZENER, Kind.TVS, Kind.TRANSISTOR)
            for member in circuit.tied(switch.net)
            for pin in circuit.pins(member)
        ):
            yield Problem(
                f"No diode at {switch.label}. The {part.value} has only one switch inside.",
                (switch,),
                fix="Add the Schottky diode from the datasheet.",
                evidence=data.source(data.diode),
            )
