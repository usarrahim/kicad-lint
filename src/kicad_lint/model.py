"""The design model every rule works on: parts, pins and nets."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property


@dataclass(frozen=True, slots=True)
class Place:
    """Where something is drawn. ``x`` and ``y`` are millimetres on the sheet."""

    sheet: str
    file: str
    """Path of the sheet file, seen from the folder of the root schematic."""
    x: float
    y: float
    uuid: str = ""
    """Id of the symbol inside the file."""


@dataclass(eq=False, slots=True)
class Pin:
    """One pin of one part."""

    part: Part
    number: str
    name: str
    kind: str
    """Electrical type as drawn in the symbol: ``input``, ``power_in``, ``passive``..."""
    net: Net = field(repr=False)
    no_connect: bool = False
    """The designer placed a no-connect flag on the pin."""
    hidden: bool = False
    place: Place | None = None
    functions: tuple[str, ...] = ()
    """What the pin of a microcontroller can do, if the symbol lists it."""

    @property
    def label(self) -> str:
        """Short text for messages, for example ``U3 pin 5 (EN)``."""
        name = f" ({self.name})" if self.name and self.name != self.number else ""
        return f"{self.part.ref} pin {self.number}{name}"

    def __repr__(self) -> str:
        return f"<Pin {self.label}>"


@dataclass(eq=False, slots=True)
class Net:
    """A group of pins that are connected to each other."""

    name: str
    pins: list[Pin] = field(default_factory=list, repr=False)
    labels: frozenset[str] = frozenset()
    """Every name written on the net: labels, global labels and power symbols."""
    power_names: frozenset[str] = frozenset()
    """The names that come from power symbols."""

    @property
    def title(self) -> str:
        """Net name for messages: ``SDA`` instead of ``/SDA``."""
        on_root = self.name.startswith("/") and "/" not in self.name[1:]
        return self.name[1:] if on_root else self.name


@dataclass(eq=False)
class Part:
    """A component. All units of a multi-unit symbol are one part."""

    ref: str
    value: str
    symbol: str
    """Library id, for example ``Device:R``."""
    footprint: str = ""
    datasheet: str = ""
    description: str = ""
    keywords: str = ""
    fields: dict[str, str] = field(default_factory=dict, repr=False)
    fitted: bool = True
    """False for parts marked "do not populate"."""
    in_bom: bool = True
    on_board: bool = True
    place: Place | None = None
    pins: list[Pin] = field(default_factory=list, repr=False)

    @cached_property
    def symbol_name(self) -> str:
        """Symbol name without the library: ``R`` for ``Device:R``."""
        return self.symbol.rpartition(":")[2]

    def __repr__(self) -> str:
        return f"<Part {self.ref} {self.value}>"


@dataclass(frozen=True, slots=True)
class Sheet:
    """One drawn page. A file that is used twice gives two sheets."""

    path: str
    file: str
    """Path of the file, seen from the folder of the root schematic."""


@dataclass(eq=False)
class Design:
    """A complete schematic."""

    name: str
    parts: list[Part] = field(default_factory=list)
    nets: list[Net] = field(default_factory=list)
    sheets: list[Sheet] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    """Things the reader could not resolve, such as a missing sheet file."""

    def part(self, ref: str) -> Part:
        """The part with this reference. Raises ``KeyError`` if there is none."""
        for part in self.parts:
            if part.ref == ref:
                return part
        raise KeyError(ref)

    def net(self, name: str) -> Net:
        """The net with this name. Raises ``KeyError`` if there is none."""
        for net in self.nets:
            if name in (net.name, net.title):
                return net
        raise KeyError(name)
