"""Reads one ``.kicad_sch`` file into plain records. Works for KiCad 6 to 10.

Coordinates are integers in units of 100 nm, the unit KiCad uses internally, so that
positions can be compared exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

from .sexpr import Node, SExprError, child, children, flag, parse, text_of

Point = tuple[int, int]
UNITS_PER_MM = 10_000

LABEL_KINDS = {"label": "local", "global_label": "global", "hierarchical_label": "hierarchical"}


class SchematicError(ValueError):
    """The file cannot be used. The message is meant for the user."""


@dataclass(slots=True)
class LibPin:
    number: str
    name: str
    kind: str
    at: Point
    hidden: bool
    alternates: dict[str, str]


@dataclass(slots=True)
class LibSymbol:
    name: str
    power: str
    """Empty for normal symbols, else ``global`` or ``local``."""
    description: str
    keywords: str
    pins: dict[tuple[int, int], list[LibPin]]
    """Pins by (unit, body style). Unit 0 and style 0 mean "all"."""
    unit_count: int

    def pins_of(self, unit: int, style: int) -> list[LibPin]:
        found = []
        for (pin_unit, pin_style), pins in self.pins.items():
            if pin_unit in (0, unit) and pin_style in (0, style):
                found.extend(pins)
        return found


class SymbolInstance(NamedTuple):
    ref: str
    unit: int
    value: str
    footprint: str


@dataclass(slots=True)
class Symbol:
    lib_id: str
    lib_name: str
    at: Point
    angle: int
    mirror: str
    unit: int
    style: int
    fitted: bool
    in_bom: bool
    on_board: bool
    uuid: str
    fields: dict[str, str]
    alternates: dict[str, str]
    """Pin number to the alternate function the designer selected."""
    instances: dict[str, tuple[str, int]]
    """Sheet path to (reference, unit)."""

    def move(self, point: Point) -> Point:
        """Turn a position inside the symbol into a position on the sheet."""
        x, y = point[0], -point[1]
        if self.angle == 90:
            x, y = y, -x
        elif self.angle == 180:
            x, y = -x, -y
        elif self.angle == 270:
            x, y = -y, x
        if self.mirror == "x":
            y = -y
        elif self.mirror == "y":
            x = -x
        return self.at[0] + x, self.at[1] + y


@dataclass(slots=True)
class Label:
    kind: str
    text: str
    at: Point


@dataclass(slots=True)
class SubSheet:
    uuid: str
    name: str
    file: str
    pins: list[tuple[str, Point]]
    fitted: bool
    in_bom: bool
    on_board: bool
    fields: dict[str, str]


@dataclass(slots=True)
class SheetFile:
    """Everything the netlister needs from one file."""

    version: int
    uuid: str
    wires: list[tuple[Point, Point]] = field(default_factory=list)
    buses: list[tuple[Point, Point]] = field(default_factory=list)
    bus_entries: list[tuple[Point, Point]] = field(default_factory=list)
    junctions: list[Point] = field(default_factory=list)
    no_connects: list[Point] = field(default_factory=list)
    labels: list[Label] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    sheets: list[SubSheet] = field(default_factory=list)
    library: dict[str, LibSymbol] = field(default_factory=dict)
    bus_aliases: dict[str, list[str]] = field(default_factory=dict)
    symbol_instances: dict[str, SymbolInstance] = field(default_factory=dict)
    """KiCad 6 keeps these in the root file, by the path of the symbol."""


def _number(text: object) -> int:
    return round(float(str(text)) * UNITS_PER_MM)


def _point(node: Node) -> Point:
    return _number(node[1]), _number(node[2])


def _position(node: Node) -> Point:
    at = child(node, "at")
    return _point(at) if at is not None else (0, 0)


def _angle(node: Node) -> int:
    at = child(node, "at")
    return round(float(at[3])) % 360 if at is not None and len(at) > 3 else 0


def _fields(node: Node) -> dict[str, str]:
    found = {}
    for prop in children(node, "property"):
        values = [v for v in prop[1:] if isinstance(v, str) and v != "private"]
        if len(values) >= 2:
            found[values[0]] = values[1]
    return found


def _ends(node: Node) -> tuple[Point, Point] | None:
    pts = child(node, "pts")
    points = [_point(p) for p in children(pts, "xy")] if pts is not None else []
    return (points[0], points[-1]) if len(points) >= 2 else None


def _lib_symbol(node: Node) -> LibSymbol:
    name = str(node[1])
    fields = _fields(node)
    power = child(node, "power")
    symbol = LibSymbol(
        name=name,
        power="" if power is None else (str(power[1]) if len(power) > 1 else "global"),
        description=fields.get("Description") or fields.get("ki_description", ""),
        keywords=fields.get("ki_keywords", ""),
        pins={},
        unit_count=1,
    )
    for body in children(node, "symbol"):
        head, _, style = str(body[1]).rpartition("_")
        unit = head.rpartition("_")[2]
        key = (int(unit), int(style)) if unit.isdigit() and style.isdigit() else (0, 0)
        symbol.unit_count = max(symbol.unit_count, key[0])
        for pin in children(body, "pin"):
            symbol.pins.setdefault(key, []).append(_lib_pin(pin))
    for pin in children(node, "pin"):
        symbol.pins.setdefault((0, 0), []).append(_lib_pin(pin))
    return symbol


def _lib_pin(node: Node) -> LibPin:
    return LibPin(
        number=text_of(node, "number"),
        name=_clean_name(text_of(node, "name")),
        kind=str(node[1]) if len(node) > 1 and isinstance(node[1], str) else "unspecified",
        at=_position(node),
        hidden=flag(node, "hide"),
        alternates={str(a[1]): str(a[2]) for a in children(node, "alternate") if len(a) > 2},
    )


def _clean_name(name: str) -> str:
    return "" if name == "~" else name


def _symbol(node: Node) -> Symbol:
    instances: dict[str, tuple[str, int]] = {}
    for project in children(child(node, "instances") or [], "project"):
        for path in children(project, "path"):
            instances[str(path[1])] = (
                text_of(path, "reference"),
                int(text_of(path, "unit", "1") or 1),
            )
    alternates = {
        str(pin[1]): text_of(pin, "alternate")
        for pin in children(node, "pin")
        if child(pin, "alternate") is not None
    }
    return Symbol(
        lib_id=text_of(node, "lib_id"),
        lib_name=text_of(node, "lib_name"),
        at=_position(node),
        angle=_angle(node),
        mirror=text_of(node, "mirror"),
        unit=int(text_of(node, "unit", "1") or 1),
        style=body_style(node),
        fitted=not flag(node, "dnp"),
        in_bom=flag(node, "in_bom", True),
        on_board=flag(node, "on_board", True),
        uuid=text_of(node, "uuid"),
        fields=_fields(node),
        alternates=alternates,
        instances=instances,
    )


def body_style(node: Node) -> int:
    """1 for the normal look of a symbol, 2 for its other look. KiCad 10 sometimes saves 0."""
    style = text_of(node, "body_style") or text_of(node, "convert")
    return (int(style) if style.isdigit() else 0) or 1


def _sub_sheet(node: Node) -> SubSheet:
    fields = _fields(node)
    return SubSheet(
        uuid=text_of(node, "uuid"),
        name=fields.get("Sheetname") or fields.get("Sheet name", ""),
        file=fields.get("Sheetfile") or fields.get("Sheet file", ""),
        pins=[(str(pin[1]), _position(pin)) for pin in children(node, "pin")],
        fitted=not flag(node, "dnp"),
        in_bom=flag(node, "in_bom", True),
        on_board=flag(node, "on_board", True),
        fields=fields,
    )


def read_sheet(text: str, name: str = "schematic") -> SheetFile:
    """Read the contents of one ``.kicad_sch`` file."""
    if text.lstrip().startswith("EESchema"):
        raise SchematicError(
            f"{name} is in the KiCad 5 format. Open it once in a newer KiCad and save it, "
            "or run: kicad-cli sch upgrade"
        )
    try:
        root = parse(text)
    except SExprError as error:
        raise SchematicError(f"{name} cannot be read: {error}") from None
    if root[0] != "kicad_sch":
        raise SchematicError(f"{name} is not a KiCad schematic")

    version = text_of(root, "version", "0")
    sheet = SheetFile(version=int(version) if version.isdigit() else 0, uuid=text_of(root, "uuid"))
    for node in root[1:]:
        if not isinstance(node, list) or not node:
            continue
        tag = node[0]
        if tag in ("wire", "bus"):
            ends = _ends(node)
            if ends is not None:
                (sheet.wires if tag == "wire" else sheet.buses).append(ends)
        elif tag == "symbol":
            sheet.symbols.append(_symbol(node))
        elif tag in LABEL_KINDS:
            sheet.labels.append(Label(LABEL_KINDS[tag], str(node[1]), _position(node)))
        elif tag == "junction":
            sheet.junctions.append(_position(node))
        elif tag == "no_connect":
            sheet.no_connects.append(_position(node))
        elif tag == "bus_entry":
            x, y = _position(node)
            size = child(node, "size")
            dx, dy = _point(size) if size is not None else (0, 0)
            sheet.bus_entries.append(((x, y), (x + dx, y + dy)))
        elif tag == "sheet":
            sheet.sheets.append(_sub_sheet(node))
        elif tag == "lib_symbols":
            for lib in children(node, "symbol"):
                symbol = _lib_symbol(lib)
                sheet.library[symbol.name] = symbol
        elif tag == "bus_alias":
            members = child(node, "members") or []
            sheet.bus_aliases[str(node[1])] = [str(m) for m in members[1:]]
        elif tag == "symbol_instances":
            for path in children(node, "path"):
                sheet.symbol_instances[str(path[1])] = SymbolInstance(
                    text_of(path, "reference"),
                    int(text_of(path, "unit", "1") or 1),
                    text_of(path, "value"),
                    text_of(path, "footprint"),
                )
    return sheet
