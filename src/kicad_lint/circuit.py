"""Answers the questions the rules ask: is this net a supply, what is it pulled up to..."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import NamedTuple

from .kinds import Kind, kind_of
from .model import Design, Net, Part, Pin
from .names import (
    clean,
    is_ground,
    is_main_supply_pin,
    is_negative,
    is_pad,
    is_supply,
    is_supply_pin,
    rail_voltage,
)
from .parts import data_for
from .regulators import part_output
from .values import parse_rating, parse_value, say_volts

_LETTER = {
    Kind.RESISTOR: "R",
    Kind.CAPACITOR: "C",
    Kind.INDUCTOR: "L",
    Kind.FERRITE: "R",
    Kind.FILTER: "C",
}
_DIODES = (Kind.DIODE, Kind.ZENER, Kind.TVS, Kind.LED)
_VALUE_FIELDS = ("Resistance", "Capacitance", "Inductance", "Value2", "VALUE", "Val")
_OUT = re.compile(
    r"\+?V?_?O(?:UT)?(?:PUT)?_?[1-6]?|VOUT_?[A-D1-6]?|[1-4]?OUT[AB1-4]?|VREG_VOUT|SYS"
)
_IN = re.compile(r"P?A?V?_?I(?:N)?(?:PUT)?_?[1-4]?|VCC|VDD|VBAT|VSUP|VSUPPLY|VS|VBUS|V\+|[1-4]IN")
_SWITCH = re.compile(r"(?:SW|LX|PH|PHASE|SWITCH|VSW|L|SW_?OUT)_?[1-4AB]?")
_FEEDBACK = re.compile(r"V?FB_?[1-4AB]?|ADJ|VADJ|FEEDBACK|VSENSE|ADJ/GND|GND/ADJ|FB/.*")
_RAIL_NAME = re.compile(r"\+?\d|\+|V(?:CC|DD|BUS|IN|BAT|SYS)|[AD]V(?:CC|DD)")
_CELL = re.compile(r"VC\d+[A-Z]?")
_ANALOG_IN = re.compile(r"[AP]?V_?IN_?\d?|VI|VL")
_HIGH_SIDE = re.compile(r"VB[1-3A-C]?|HB[1-3A-C]?|HO[1-3A-C]?|BO?O?ST\w?|H?GH")
# Chargers for a single lithium cell.
_CELL_CHARGER = re.compile(
    r"H?T[PC]40(?:5[4-7])|[LX]TC?4054|MCP738(?:1[12]|3[1-4]|71)|BQ2(?:407|408|409|104|5185|560|561|562|589)"
    r"|IP5306|TP5000|CN3065|NPM1300"
)
# USB Power Delivery: VBUS can be more than 5 V then.
_POWER_DELIVERY = re.compile(
    r"CH224|HUSB23|STUSB|FUSB30|IP27|CYPD|TPS65[89]|TPS25[78]|AP33772|AP43771|PTN5110|SW35|MAX7795"
)
_REGULATOR_WORDS = re.compile(
    r"regulator|\bldo\b|step.?(?:down|up)|buck|boost|dc.?dc|switcher", re.I
)


class Source(NamedTuple):
    """The voltage of a rail, in volts and in words."""

    volts: float
    text: str
    """``5 V``, ``5 V from USB`` or ``up to 4.2 V from a lithium cell``."""
    exact: bool = True


@dataclass(frozen=True, slots=True, eq=False)
class Element:
    """A two-terminal piece of a part. A resistor array has several."""

    part: Part
    kind: Kind
    a: Pin
    b: Pin
    value: float | None = None
    oriented: bool = False
    """For diodes: ``a`` is known to be the anode and ``b`` the cathode."""

    def other(self, net: Net) -> Net:
        return self.b.net if self.a.net is net else self.a.net

    def pin_on(self, net: Net) -> Pin:
        return self.a if self.a.net is net else self.b

    @property
    def shorted(self) -> bool:
        return self.a.net is self.b.net


@dataclass(frozen=True, slots=True, eq=False)
class Regulator:
    """A chip that makes a supply voltage."""

    part: Part
    inputs: tuple[Pin, ...]
    outputs: tuple[Net, ...]
    """The regulated nets, behind the inductor if there is one."""
    switch: Pin | None
    feedback: Pin | None
    fixed: float | None
    """Output voltage according to the part number."""


def is_ground_pin(pin: Pin) -> bool:
    """A ground by its name. The motor drivers of ST have VS, GND and a logic supply called VSS."""
    if clean(pin.name) == "VSS" and {"VS", "GND"} <= {clean(other.name) for other in pin.part.pins}:
        return False
    return is_ground(pin.name)


class Circuit:
    """A design with everything that can be worked out from it."""

    def __init__(self, design: Design, voltages: dict[str, float] | None = None) -> None:
        self.design = design
        self.given_voltages = {clean(name): volts for name, volts in (voltages or {}).items()}
        self._kinds = {id(part): kind_of(part) for part in design.parts}
        self.parts = [
            part
            for part in design.parts
            if part.on_board and (part.fitted or self._is_copper(part))
        ]
        self._present = {id(part) for part in self.parts}
        self._ground: dict[int, bool] = {}
        self._supply: dict[int, bool] = {}

    # --- parts ---

    def _is_copper(self, part: Part) -> bool:
        """Net ties and closed solder jumpers are part of the board. Nobody has to fit them."""
        return self.kind(part) is Kind.NET_TIE or (
            self.kind(part) is Kind.JUMPER and "bridged" in part.symbol_name.lower()
        )

    def kind(self, part: Part) -> Kind:
        return self._kinds[id(part)]

    def of_kind(self, *kinds: Kind) -> list[Part]:
        return [part for part in self.parts if self.kind(part) in kinds]

    def is_present(self, part: Part) -> bool:
        """False for parts that are not fitted."""
        return id(part) in self._present

    def pins(self, net: Net) -> list[Pin]:
        """The pins of fitted parts on a net."""
        return [pin for pin in net.pins if id(pin.part) in self._present]

    def value(self, part: Part) -> float | None:
        letter = _LETTER.get(self.kind(part))
        if letter is None:
            return None
        for text in (part.value, *(part.fields.get(name, "") for name in _VALUE_FIELDS)):
            found = parse_value(text, letter)
            if found is not None:
                return found
        return None

    @staticmethod
    def rating(part: Part) -> float | None:
        """Voltage rating of a capacitor, if somebody wrote it down."""
        found = parse_rating(part.value)
        for name, text in part.fields.items():
            if found is None and "volt" in name.lower():
                found = parse_rating(text if "V" in text.upper() else f"{text}V")
        return found

    # --- two-terminal elements ---

    @cached_property
    def elements(self) -> list[Element]:
        return [element for part in self.parts for element in self.split(part)]

    @cached_property
    def _by_net(self) -> dict[int, list[Element]]:
        found: dict[int, list[Element]] = defaultdict(list)
        for element in self.elements:
            found[id(element.a.net)].append(element)
            if not element.shorted:
                found[id(element.b.net)].append(element)
        return found

    def at(self, net: Net, *kinds: Kind) -> list[Element]:
        """Elements with one end on ``net``."""
        found = self._by_net.get(id(net), [])
        return [e for e in found if not e.shorted and (not kinds or e.kind in kinds)]

    def split(self, part: Part) -> Iterator[Element]:
        """The two-terminal elements of a part."""
        kind, pins = self.kind(part), part.pins
        value = self.value(part)
        if kind in _DIODES:
            yield from _diodes(part, kind)
        elif len(pins) == 2:
            yield Element(part, kind, pins[0], pins[1], value)
        elif kind in (Kind.RESISTOR, Kind.CAPACITOR):
            yield from (Element(part, kind, a, b, value) for a, b in _array(pins))
        elif kind is Kind.FILTER:
            yield from self._filter(part)
        elif kind is Kind.JUMPER and "bridged12" in part.symbol_name.lower():
            yield Element(part, kind, pins[0], pins[1], None)
        elif kind is Kind.CRYSTAL:
            ends = [pin for pin in pins if not is_ground(pin.name) and not self.is_ground(pin.net)]
            if len(ends) == 2:
                yield Element(part, kind, ends[0], ends[1], None)
        elif kind is Kind.POTENTIOMETER and len(pins) >= 3:
            yield Element(part, kind, pins[0], pins[1], None)
            yield Element(part, kind, pins[1], pins[2], None)
        elif kind in (Kind.SWITCH, Kind.FUSE, Kind.NET_TIE, Kind.FERRITE, Kind.INDUCTOR):
            nets = list({id(pin.net): pin for pin in pins if pin.kind != "no_connect"}.values())
            yield from (Element(part, kind, nets[0], other, value) for other in nets[1:])

    def _filter(self, part: Part) -> Iterator[Element]:
        """A filter with three pins: straight through, with a capacitor to the middle pin."""
        ground = [p for p in part.pins if is_ground(p.name)] or part.pins[:0]
        ground = ground or [p for p in part.pins if p.number == "2"]
        ends = [pin for pin in part.pins if pin not in ground]
        if len(ends) == 2 and ground:
            yield Element(part, Kind.FERRITE, ends[0], ends[1])
            for end in ends:
                yield Element(part, Kind.CAPACITOR, end, ground[0], self.value(part))

    # --- regulators ---

    @cached_property
    def regulators(self) -> list[Regulator]:
        found = (self._regulator(part) for part in self.of_kind(Kind.CHIP))
        return [regulator for regulator in found if regulator is not None]

    def _regulator(self, part: Part) -> Regulator | None:
        def named(pattern: re.Pattern[str]) -> list[Pin]:
            return [pin for pin in part.pins if pattern.fullmatch(clean(pin.name))]

        inputs, outputs = named(_IN), named(_OUT)
        switches, feedback = named(_SWITCH), named(_FEEDBACK)
        fixed, data = part_output(part), data_for(part)
        library = part.symbol.partition(":")[0]
        text = f"{part.description} {part.keywords}"
        if not inputs or not (outputs or switches):
            return None
        if (
            not library.startswith(("Regulator_Linear", "Regulator_Switching"))
            and fixed is None
            and not (data and (data.ref or data.dropout))
            and not _REGULATOR_WORDS.search(text)
            and not (feedback and switches)
        ):
            return None
        if len(part.pins) > 40 or any(clean(pin.name) == "IP+" for pin in part.pins):
            return None  # a controller, or a current sensor
        if re.search(r"\d\s*[MK]HZ|oscillator", f"{part.value} {text}", re.IGNORECASE):
            return None
        coil = None
        nets = list({id(pin.net): pin.net for pin in outputs}.values())
        for pin in (*switches, *outputs):
            if self.is_supply(pin.net):
                continue
            behind = next(
                (e.other(net) for net in self.joined(pin.net) for e in self.at(net, Kind.INDUCTOR)),
                None,
            )
            if behind is None:
                continue
            own = [other for other in part.pins if other.net is behind]
            senses = any(p not in feedback and p not in outputs for p in own)
            if pin in outputs and senses:
                continue  # the coil between the switch pin and this output
            coil = pin
            if any(p in inputs or p in switches for p in own):
                nets = [net for net in nets if net is not pin.net]  # a boost converter
            elif not (outputs and senses):  # some chips measure the current behind the coil
                nets = [behind]
            break
        named_in = [pin for pin in inputs if "IN" in clean(pin.name)]
        if named_in:
            inputs = named_in  # VCC is the internal supply then
        return Regulator(
            part, tuple(inputs), tuple(nets), coil, feedback[0] if feedback else None, fixed
        )

    # --- nets ---

    def is_ground(self, net: Net) -> bool:
        key = id(net)
        if key not in self._ground:
            self._ground[key] = self._find_ground(net)
        return self._ground[key]

    def _find_ground(self, net: Net) -> bool:
        names = net.power_names or net.labels
        grounded = {id(pin.part) for pin in net.pins if is_ground_pin(pin)}
        supplied = {
            id(pin.part)
            for pin in net.pins
            if is_main_supply_pin(pin.name, pin.kind)
            or (is_ground(pin.name) and not is_ground_pin(pin))
        }
        if any(is_ground(name) or clean(name) == "PE" for name in names):
            # Some people call the positive rail VSS.
            wrong_name = all("VSS" in clean(name) for name in names)
            return not (wrong_name and len(supplied) > len(grounded))
        if any(is_supply(name) or is_negative(name) for name in names):
            return False
        # The name says nothing. Somebody drew a power symbol, so one ground pin is enough.
        return len(grounded) >= (1 if net.power_names else 2) and not supplied

    def is_supply(self, net: Net) -> bool:
        """A positive rail."""
        key = id(net)
        if key not in self._supply:
            self._supply[key] = self._find_supply(net)
        return self._supply[key]

    def _find_supply(self, net: Net) -> bool:
        if self.is_ground(net) or self.is_negative(net):
            return False
        if any(name.strip() for name in net.power_names):
            return True
        feeds = {id(p.part) for p in net.pins if is_main_supply_pin(p.name, p.kind)}
        smoothed = any(self.is_ground(e.other(net)) for e in self.at(net, Kind.CAPACITOR))
        if any(is_supply(label) for label in net.labels):
            return bool(feeds) or smoothed or any(p.kind == "power_out" for p in net.pins)
        if len(feeds) >= 2 and smoothed:
            return True
        return (smoothed or not self.at(net, Kind.INDUCTOR)) and any(
            p.kind == "power_out" and clean(p.name) in ("VO", "VOUT", "OUT", "VOUT1", "VOUT2")
            for p in net.pins
        )

    def shorted_names(self, net: Net) -> list[str]:
        """The names of different rails on this net, if somebody drew two rails as one."""
        names = sorted(net.labels | net.power_names)
        if len(names) < 2:
            return []
        grounds = [name for name in names if is_ground(name) and not clean(name)[-1].isdigit()]
        rails = [name for name in names if is_supply(name) and _RAIL_NAME.match(clean(name))]
        if grounds and rails:
            return [grounds[0], rails[0]]
        by_volts = {volts: name for name in rails if (volts := rail_voltage(name))}
        if by_volts and max(by_volts) > 1.1 * min(by_volts):
            return [by_volts[min(by_volts)], by_volts[max(by_volts)]]
        return []

    @staticmethod
    def is_negative(net: Net) -> bool:
        return any(is_negative(name) for name in (net.power_names or net.labels))

    def is_rail(self, net: Net) -> bool:
        """A supply of either sign, or a ground."""
        return self.is_ground(net) or self.is_negative(net) or self.is_supply(net)

    def is_tie(self, element: Element) -> bool:
        """Does this element connect its two nets for direct current?"""
        if element.kind in (Kind.FERRITE, Kind.NET_TIE, Kind.FUSE):
            return True
        if element.kind is Kind.RESISTOR:
            return element.value is not None and element.value < 0.6
        if element.kind is Kind.JUMPER:
            return "bridged" in element.part.symbol_name.lower()
        return False

    def reach(
        self, net: Net, passes: Callable[[Element], bool], stop_at_rails: bool = True
    ) -> list[Net]:
        """``net`` and all nets behind the elements that ``passes`` accepts."""
        seen, queue = {id(net): net}, [net]
        while queue:
            here = queue.pop()
            if stop_at_rails and here is not net and self.is_rail(here):
                continue
            for element in self.at(here):
                there = element.other(here)
                if id(there) not in seen and passes(element):
                    seen[id(there)] = there
                    queue.append(there)
        return list(seen.values())

    def tied(self, net: Net) -> list[Net]:
        """The rail a net belongs to: across ferrites, fuses, 0 ohm links and closed jumpers."""
        return self.reach(net, self.is_tie, stop_at_rails=False)

    def _is_low(self, element: Element) -> bool:
        """A tie or a resistor of a few ohms."""
        return self.is_tie(element) or (
            element.kind is Kind.RESISTOR and element.value is not None and element.value <= 10
        )

    def near(self, net: Net) -> list[Net]:
        """Like ``tied``, but also across coils, switches, open jumpers and a few ohms."""
        kinds = (Kind.JUMPER, Kind.SWITCH, Kind.INDUCTOR)
        return self.reach(net, lambda e: e.kind in kinds or self._is_low(e), stop_at_rails=False)

    def joined(self, net: Net) -> list[Net]:
        """The nets that belong to a switched node: across fuses, ties and a few ohms."""
        return [n for n in self.reach(net, self._is_low) if n is net or not self.is_rail(n)]

    def line(self, net: Net) -> list[Net]:
        """A signal line: the net and what follows small series resistors, jumpers and coils."""

        def passes(e: Element) -> bool:
            if e.kind is Kind.RESISTOR:
                return e.value is not None and e.value <= 1000
            return e.kind in (Kind.JUMPER, Kind.INDUCTOR) or self.is_tie(e)

        return [
            found for found in self.reach(net, passes) if found is net or not self.is_rail(found)
        ]

    def pulls(self, net: Net, switches: bool = False) -> list[tuple[Net, float | None]]:
        """The rails a net reaches through resistors, each with the resistance (None: unknown).

        With ``switches`` also the rails it reaches only while a switch is closed.
        """
        found: dict[int, tuple[Net, float | None]] = {}
        queue: list[tuple[Net, float | None]] = [(net, 0.0)]
        seen = {id(net)}
        while queue:
            here, ohms = queue.pop(0)
            for e in self.at(here):
                there = e.other(here)
                if id(there) in seen:
                    continue
                if e.kind is Kind.RESISTOR:
                    total = None if ohms is None or e.value is None else ohms + e.value
                elif (
                    e.kind is Kind.JUMPER or (switches and e.kind is Kind.SWITCH) or self.is_tie(e)
                ):
                    total = ohms
                else:
                    continue
                seen.add(id(there))
                if self.is_rail(there) or self._looks_like_rail(there):
                    found[id(there)] = (there, total)
                else:
                    queue.append((there, total))
        return list(found.values())

    def _looks_like_rail(self, net: Net) -> bool:
        """A net that is a supply by its name, its number of resistors or its supply pins."""
        return (
            any(is_supply(label) for label in net.labels)
            or len(self.at(net, Kind.RESISTOR)) >= 4
            or any(is_main_supply_pin(pin.name, pin.kind) for pin in net.pins)
        )

    def capacitors_to_ground(self, nets: Iterable[Net], part: Part | None = None) -> list[Element]:
        """Capacitors from ``nets`` to a ground, or to a ground or supply pin of ``part``."""
        own = {
            id(pin.net)
            for pin in (part.pins if part else ())
            if is_ground(pin.name) or is_supply_pin(pin.name, pin.kind)
        }
        found = {}
        for net in nets:
            for element in self.at(net, Kind.CAPACITOR):
                other = element.other(net)
                if id(other) in own or self.is_ground(other) or self.is_negative(other):
                    found[id(element)] = element
        return list(found.values())

    # --- voltages ---

    @cached_property
    def _voltages(self) -> dict[int, float]:
        found: dict[int, float] = {}
        for net in self.design.nets:
            for name in net.power_names or net.labels:
                if clean(name) in self.given_voltages:
                    found[id(net)] = self.given_voltages[clean(name)]
        for net in self.design.nets:
            if id(net) in found:
                continue
            if self.is_ground(net):
                found[id(net)] = 0.0
            elif self.is_supply(net) or self.is_negative(net):
                named = {rail_voltage(name) for name in (net.power_names or net.labels)} - {None}
                if len(named) == 1:
                    volts = named.pop()
                    if volts is not None:
                        found[id(net)] = volts
        self._spread(found)
        for regulator in self.regulators:
            if regulator.fixed is not None and len(regulator.outputs) == 1:
                found.setdefault(id(regulator.outputs[0]), regulator.fixed)
        self._spread(found)
        return found

    def _spread(self, volts: dict[int, float]) -> None:
        """Ferrites, fuses and 0 ohm links carry a voltage on to the next net."""
        for net in self.design.nets:
            if volts.get(id(net)):
                for other in self.reach(net, self._feeds, stop_at_rails=False):
                    volts.setdefault(id(other), volts[id(net)])

    def _feeds(self, element: Element) -> bool:
        """A closed connection between two nets that are not ground."""
        ends = (element.a.net, element.b.net)
        return self.is_tie(element) and not any(self.is_ground(net) for net in ends)

    def voltage(self, net: Net) -> float | None:
        """The voltage of a rail as far as its name tells. Ground is 0."""
        return self._voltages.get(id(net))

    @cached_property
    def _sources(self) -> dict[int, Source]:
        """Rails without a voltage in their name that hang on a USB socket or a lithium cell."""
        found: dict[int, Source] = {}

        def spread(net: Net, source: Source) -> None:
            if not self.is_ground(net):
                nets = self.reach(net, self._feeds, stop_at_rails=False)
                found.update({id(n): source for n in nets})

        names = {id(part): clean(f"{part.value} {part.symbol}") for part in self.parts}
        if not any(_POWER_DELIVERY.search(name) for name in names.values()):
            for part in self.of_kind(Kind.CONNECTOR):
                if "USB" in names[id(part)]:
                    for pin in part.pins:
                        if clean(pin.name).startswith("VBUS"):
                            spread(pin.net, Source(5.0, "5 V from USB", exact=False))
        for part in self.of_kind(Kind.CHIP):
            if any(_CELL_CHARGER.match(clean(name)) for name in (part.value, part.symbol_name)):
                for pin in part.pins:
                    if clean(pin.name) in ("BAT", "VBAT", "BATT"):
                        spread(pin.net, Source(4.2, "up to 4.2 V from a lithium cell", exact=False))
        return found

    def source(self, net: Net) -> Source | None:
        """The highest voltage a rail is known to have."""
        volts = self.voltage(net)
        return self._sources.get(id(net)) if volts is None else Source(volts, say_volts(volts))

    # --- pins ---

    @staticmethod
    def is_supply_pin(pin: Pin) -> bool:
        return is_supply_pin(pin.name, pin.kind)

    def supply_pins(self, part: Part) -> list[Pin]:
        """The connected pins through which a chip gets its main supply."""
        pins = [
            pin
            for pin in part.pins
            if is_main_supply_pin(pin.name, pin.kind)
            and not pin.name.startswith("~{")
            and not self.is_open(pin)
        ]
        if any(pin.kind == "power_in" for pin in pins):
            # The analog input of a converter is also called VIN.
            pins = [p for p in pins if p.kind != "input" or not _ANALOG_IN.fullmatch(clean(p.name))]
        if any(_HIGH_SIDE.fullmatch(clean(pin.name)) for pin in part.pins):
            # Half-bridge drivers call the switched node VS.
            pins = [pin for pin in pins if not re.fullmatch(r"VS\w?", clean(pin.name))]
        if any(_CELL.fullmatch(clean(pin.name)) for pin in part.pins):
            # V5 is the fifth cell of a battery here.
            pins = [pin for pin in pins if not re.fullmatch(r"V\d", clean(pin.name))]
        return pins

    @staticmethod
    def is_ground_pin(pin: Pin) -> bool:
        return is_ground_pin(pin) or is_pad(pin.name)

    def is_open(self, pin: Pin) -> bool:
        """Nothing is connected to the pin."""
        return len(pin.net.pins) == 1 and not pin.net.power_names


def _diodes(part: Part, kind: Kind) -> Iterator[Element]:
    """The diodes of a part. Only for a single diode the pin names tell which end is which."""
    if any(clean(pin.name) in ("~", "AC", "AC1", "AC2") for pin in part.pins if len(part.pins) > 3):
        return  # a bridge rectifier
    single = len({pin.number for pin in part.pins}) == 2
    anodes = [
        pin for pin in part.pins if re.fullmatch(r"A\d?|ANODE|\+|A[12]|[RGBW]A", clean(pin.name))
    ]
    cathodes = [
        pin
        for pin in part.pins
        if re.fullmatch(r"K\d?|C|CATHODE|-|[RGBWY]?K|K[12]", clean(pin.name))
    ]
    if len(anodes) == 1 and cathodes:
        yield from (Element(part, kind, anodes[0], pin, oriented=single) for pin in cathodes)
    elif len(cathodes) == 1 and anodes:
        yield from (Element(part, kind, pin, cathodes[0], oriented=single) for pin in anodes)
    elif single:
        yield Element(part, kind, part.pins[0], part.pins[1])


def _array(pins: list[Pin]) -> Iterator[tuple[Pin, Pin]]:
    """Pairs of pins that belong to the same resistor inside an array."""
    pairs: dict[str, list[Pin]] = defaultdict(list)
    common = None
    for pin in pins:
        name = clean(pin.name)
        match = re.fullmatch(r"([RC]\d+)(?:[._-](\d))?", name)
        if name in ("COMMON", "COM"):
            common = pin
        elif match:
            pairs[match[1]].append(pin)
    if common is not None:
        yield from ((common, pin) for group in pairs.values() for pin in group)
        return
    named = [tuple(group) for group in pairs.values() if len(group) == 2]
    if named:
        yield from ((a, b) for a, b in named)
        return
    numbered = {pin.number: pin for pin in pins}
    count = len(pins)
    if count % 2 == 0 and all(str(i) in numbered for i in range(1, count + 1)):
        # Chip arrays: pin 1 sits opposite the last pin.
        for i in range(1, count // 2 + 1):
            yield numbered[str(i)], numbered[str(count + 1 - i)]
