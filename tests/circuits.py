"""Builds circuits for the rule tests from a few lines of text.

Every line is a part: reference, value and then its pins::

    R1 10k +3V3 SDA
    U1 AMS1117-3.3 GND=GND VO=+3V3 VI=+5V

Parts with two pins list their nets. A diode or LED starts with the anode, a polarised capacitor
(``CP1``) with the plus side. An underscore in the value of such a part stands for a space.
``Q1 BC847@SOT-23 B=...`` gives a part a footprint, also with a library: ``@LED_SMD:LED_0603``.
``Transistor_BJT:BC161!BC338`` is the symbol BC161 with the value BC338. An underscore behind the
exclamation mark stands for a space as well.
Chips name their pins, and ``name:kind`` sets the electrical type. The pins get the numbers 1, 2,
3... or the one behind a hash sign: ``D+#A6``. ``PB6[I2C1_SCL,USART1_TX]`` lists what a pin can do.
``GPIO0..GPIO9=`` writes ten unconnected pins. Nets that start with a dollar sign have no name,
``+3V3|+5V`` is one net with two names, and an empty net is an unconnected pin.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from kicad_lint.circuit import Circuit
from kicad_lint.model import Design, Net, Part, Pin

# Reference letters -> library symbol and pin names of parts with two pins.
_TWO_PINS = {
    "R": ("Device:R", "~", "~"),
    "C": ("Device:C", "~", "~"),
    "CP": ("Device:C_Polarized", "~", "~"),
    "L": ("Device:L", "1", "2"),
    "FB": ("Device:FerriteBead", "~", "~"),
    "F": ("Device:Fuse", "~", "~"),
    "D": ("Device:D", "A", "K"),
    "LED": ("Device:LED", "A", "K"),
    "Y": ("Device:Crystal", "1", "2"),
    "SW": ("Switch:SW_Push", "1", "2"),
    "JP": ("Jumper:SolderJumper_2_Open", "A", "B"),
    "K": ("Relay:G5V-1", "~", "~"),
    "M": ("Motor:Motor_DC", "+", "-"),
    "TP": ("Connector:TestPoint", "1", "1"),
    "NT": ("Device:NetTie_2", "1", "2"),
    "BT": ("Device:Battery_Cell", "+", "-"),
}
_POWER_OUT = re.compile(r"VO|VOUT|OUT|SW|LX")
_POWER_IN = re.compile(r"[AD]?GND|VSS|V[IS]|VIN|VCC|VDD\w*|VDDA|IOVDD|V\+|VBUS|VBAT")
_GPIO = re.compile(r"P[A-K]\d+|(?:GP)?IO\d+|GPIO\d+.*|SDA|SCL")
_POWER_NAME = re.compile(r"[+-]\d|A?GND|\+?VCC$")


def _kind(name: str, prefix: str) -> str:
    if prefix in ("J", "Q"):
        return "passive"
    for pattern, kind in (
        (_POWER_OUT, "power_out"),
        (_POWER_IN, "power_in"),
        (_GPIO, "bidirectional"),
    ):
        if pattern.fullmatch(name):
            return kind
    return "input"


def _written_out(pins: list[str]) -> Iterator[str]:
    for item in pins:
        many = re.fullmatch(r"([A-Z]+)(\d+)\.\.\1(\d+)=", item)
        if many:
            yield from (f"{many[1]}{i}=" for i in range(int(many[2]), int(many[3]) + 1))
        else:
            yield item


def design(text: str) -> Design:
    made = Design("test")
    nets: dict[str, Net] = {}

    def net(text: str) -> Net:
        key = text or f"unconnected {len(made.nets)}"
        if key not in nets:
            names = [name for name in text.split("|") if name and not name.startswith("$")]
            power = frozenset(name for name in names if _POWER_NAME.match(name))
            title = names[0] if names else f"Net-({key.lstrip('$')})"
            nets[key] = Net(title, labels=frozenset(names) - power, power_names=power)
            made.nets.append(nets[key])
        return nets[key]

    for line in filter(str.strip, text.splitlines()):
        ref, value, *pins = line.split()
        prefix = re.match(r"[A-Z]+", ref)[0]  # type: ignore[index]
        value, _, package = value.partition("@")
        footprint = package if ":" in package else f"Package:{package}" if package else ""
        library, _, name = value.rpartition(":")
        name, _, other = name.partition("!")
        other = other.replace("_", " ")
        if "=" in pins[0]:
            part = Part(ref, other or name, f"{library or 'test'}:{name}", footprint)
            for number, item in enumerate(_written_out(pins), 1):
                label, _, target = item.partition("=")
                label, _, kind = label.partition(":")
                label, _, functions = label.partition("[")
                label, _, own_number = label.partition("#")
                pin = Pin(
                    part,
                    own_number or str(number),
                    label,
                    kind or _kind(label, prefix),
                    net(target),
                    functions=tuple(filter(None, functions.rstrip("]").split(","))),
                )
                part.pins.append(pin)
        else:
            symbol, *names = _TWO_PINS[prefix]
            symbol = f"{library}:{name}" if library else symbol
            part = Part(ref, other or name.replace("_", " "), symbol, footprint)
            numbers = ("2", "1") if prefix in ("D", "LED") else ("1", "2")
            for number, label, target in zip(numbers, names, pins, strict=False):
                part.pins.append(Pin(part, number, label, "passive", net(target)))
        for pin in part.pins:
            pin.net.pins.append(pin)
        made.parts.append(part)
    return made


def circuit(text: str, **options) -> Circuit:
    return Circuit(design(text), **options)
