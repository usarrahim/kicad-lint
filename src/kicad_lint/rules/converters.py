"""Rules about switching regulators."""

from __future__ import annotations

import re
from collections.abc import Iterator

from ..circuit import Circuit, Element
from ..finding import Problem
from ..kinds import Kind
from ..model import Pin
from ..names import clean
from . import ERROR, rule

_BOOT = re.compile(r"BST|BOOT|BS|CB|CBOOT|VBST|BOOST|BTST|C_?BST|VBOOT|BOOT_?1")
_SWITCH = re.compile(r"(?:SW|LX|PH|PHASE|SWITCH|VSW|SW_?NODE)_?[1-3]?")


def _is_small(element: Element) -> bool:
    return element.kind is Kind.RESISTOR and (element.value or 0) <= 100


@rule("bootstrap-capacitor", "Converter without a bootstrap capacitor", ERROR)
def bootstrap_capacitor(circuit: Circuit) -> Iterator[Problem]:
    """The upper transistor of a step-down converter needs a capacitor from BOOT to SW."""
    for part in circuit.of_kind(Kind.CHIP):
        boots = [pin for pin in part.pins if _BOOT.fullmatch(clean(pin.name))]
        switches = [pin for pin in part.pins if _SWITCH.fullmatch(clean(pin.name))]
        if len(boots) != 1 or not switches or all(circuit.is_open(pin) for pin in switches):
            continue
        boot = boots[0]
        if part.value.upper().startswith("LMQ"):
            continue  # the capacitor is inside
        targets = {id(net) for pin in switches for net in circuit.reach(pin.net, _is_small, False)}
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
    """The switch pin of a converter leads to no inductor."""
    for regulator in circuit.regulators:
        part = regulator.part
        switches = [
            pin
            for pin in part.pins
            if _SWITCH.fullmatch(clean(pin.name)) and pin.kind not in ("input", "no_connect")
        ]
        if not switches or regulator.switch is not None or _POWER_MODULE.match(clean(part.value)):
            continue
        if any(_is_magnetic(circuit, pin) for switch in switches for pin in switch.net.pins):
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


# Converters with one transistor inside. They need a diode that carries the current when it is off.
_ONE_SWITCH = re.compile(
    r"^(?:LM257[4-7]|LM259[4-9]|LM267\d|LM258[578]|LMR140\d\d|LMR160\d\d|TPS543[01]|TPS5433[12]"
    r"|TPS54[12][46]0|TPS543[46][01]|TPS545[46][01]|TPS6104[01]|XL1509|XL2596|XL40[01][156]|XL7015"
    r"|XL60[01]9|MC3[34]063|MP1584|MP2359|LT1076|LT1376|MT3608|SX1308|SDB628|B628|FP6293)(?!\d)",
    re.IGNORECASE,
)


@rule("catch-diode", "Converter without its diode", ERROR)
def catch_diode(circuit: Circuit) -> Iterator[Problem]:
    """A converter with a single switch inside needs a diode at the switch pin."""
    for regulator in circuit.regulators:
        part = regulator.part
        if not any(_ONE_SWITCH.match(clean(t)) for t in (part.value, part.symbol_name)):
            continue
        if regulator.switch is None or circuit.is_open(regulator.switch):
            continue
        net = regulator.switch.net
        if not any(
            circuit.kind(pin.part) in (Kind.DIODE, Kind.ZENER, Kind.TVS, Kind.TRANSISTOR)
            for member in circuit.tied(net)
            for pin in circuit.pins(member)
        ):
            yield Problem(
                f"No diode at {regulator.switch.label}. {part.value} has no second switch inside.",
                (regulator.switch,),
                fix="Add the Schottky diode from the datasheet.",
            )
