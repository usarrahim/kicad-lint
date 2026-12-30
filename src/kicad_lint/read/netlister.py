"""Turns drawn schematics into parts, pins and nets, following the rules KiCad uses.

The result is compared with ``kicad-cli`` on real projects, see ``docs/netlist-check.md``.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

from ..model import Design, Net, Part, Pin, Place, Sheet
from .bus import Bus, parse_bus
from .sch_file import (
    UNITS_PER_MM,
    LibPin,
    LibSymbol,
    Point,
    SchematicError,
    SheetFile,
    SubSheet,
    Symbol,
    read_sheet,
)

_ESCAPES = {
    "slash": "/",
    "backslash": "\\",
    "space": " ",
    "colon": ":",
    "dblquote": '"',
    "quote": "'",
    "lt": "<",
    "gt": ">",
    "bar": "|",
    "tab": "\t",
    "return": "\n",
    "brace": "{",
    "comma": ",",
    "amp": "&",
}
_ESCAPE = re.compile(r"\{(" + "|".join(_ESCAPES) + r")\}")
_VARIABLE = re.compile(r"\$\{([^${}]+)\}")

# Before KiCad 8 the hidden pin of a power symbol named the net, not the value next to it.
_POWER_NAMED_BY_VALUE = 20230221

# How strongly an item names its net. The order is KiCad's.
_PIN, _SHEET_PIN, _HIERARCHICAL, _LOCAL, _LOCAL_POWER, _POWER, _GLOBAL = range(1, 8)
_STRENGTH = {"global": _GLOBAL, "local": _LOCAL, "hierarchical": _HIERARCHICAL}


def unescape(text: str) -> str:
    """KiCad stores special characters as words: ``SPI{slash}SCK`` is ``SPI/SCK``."""
    return _ESCAPE.sub(lambda m: _ESCAPES[m[1]], text) if "{" in text else text


class _Groups:
    """Union-find over integers."""

    def __init__(self) -> None:
        self.parent: list[int] = []

    def new(self) -> int:
        self.parent.append(len(self.parent))
        return len(self.parent) - 1

    def find(self, node: int) -> int:
        parent = self.parent
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    def join(self, a: int, b: int) -> None:
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


class _Lines:
    """Finds the wires that pass through a point."""

    def __init__(self, segments: Iterable[tuple[Point, Point]]) -> None:
        self.horizontal: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
        self.vertical: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
        self.sloped: list[tuple[Point, Point, int]] = []
        for index, ((x1, y1), (x2, y2)) in enumerate(segments):
            if y1 == y2:
                self.horizontal[y1].append((min(x1, x2), max(x1, x2), index))
            elif x1 == x2:
                self.vertical[x1].append((min(y1, y2), max(y1, y2), index))
            else:
                self.sloped.append(((x1, y1), (x2, y2), index))

    def through(self, point: Point) -> list[int]:
        x, y = point
        found = [i for low, high, i in self.horizontal.get(y, ()) if low <= x <= high]
        found += [i for low, high, i in self.vertical.get(x, ()) if low <= y <= high]
        for (x1, y1), (x2, y2), i in self.sloped:
            if min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
                length = max(abs(x2 - x1), abs(y2 - y1))
                if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) <= length:
                    found.append(i)
        return found


@dataclass(slots=True)
class _Instance:
    """One sheet of the design. A file used twice gives two instances."""

    name: str
    file: Path
    shown: str
    """The file as messages name it."""
    sheet: SheetFile
    path: str
    old_path: str
    variables: dict[str, str]
    fitted: bool = True
    in_bom: bool = True
    on_board: bool = True


@dataclass(slots=True)
class _Driver:
    """Something that gives its net a name."""

    node: int
    strength: int
    name: str
    text: str

    @property
    def rank(self) -> tuple[int, int, str]:
        """The driver with the lowest rank names the net."""
        return -self.strength, self.name.count("/"), self.name


@dataclass(slots=True)
class _DrawnPin:
    node: int
    part: Part
    unit_ref: str
    """Reference with the unit letter, such as ``U1B``. KiCad uses it in net names."""
    number: str
    name: str
    kind: str
    hidden: bool
    place: Place


@dataclass(slots=True)
class _BusUse:
    """A bus label or a bus pin of a sub-sheet."""

    node: int
    bus: Bus | None
    """None for a plain name on a bus line, which only passes the bus on."""
    strength: int
    scope: str
    shared: set[str]
    """Global names on the same sheet."""

    @property
    def size(self) -> int:
        return len(self.bus.members) if self.bus else 0


@dataclass(slots=True)
class _BusNets:
    """The nets a bus carries, as nodes."""

    vector: bool
    strength: int
    by_name: dict[str, int] = field(default_factory=dict)
    by_position: dict[int, int] = field(default_factory=dict)


@dataclass(slots=True)
class _State:
    root: SheetFile
    aliases: dict[str, list[str]]
    groups: _Groups = field(default_factory=_Groups)
    names: dict[tuple[str, str], int] = field(default_factory=dict)
    drivers: list[_Driver] = field(default_factory=list)
    pins: list[_DrawnPin] = field(default_factory=list)
    flagged: list[int] = field(default_factory=list)
    buses: list[_BusUse] = field(default_factory=list)
    bus_ports: dict[tuple[str, str], list[int]] = field(default_factory=lambda: defaultdict(list))
    parts: dict[tuple[str, str], Part] = field(default_factory=dict)
    units: set[tuple[tuple[str, str], int]] = field(default_factory=set)

    def named(self, scope: str, name: str) -> int:
        """The node that stands for a name inside a scope."""
        key = (scope, name)
        if key not in self.names:
            self.names[key] = self.groups.new()
        return self.names[key]


def load_schematic(path: Path | str) -> Design:
    """Read a root ``.kicad_sch`` file with all its sub-sheets."""
    root = Path(path)
    if not root.is_file():
        raise SchematicError(f"{root} does not exist")
    design = Design(name=root.stem)
    instances, aliases = _open_sheets(root, design)
    state = _State(root=instances[0].sheet, aliases=aliases)
    for instance in instances:
        design.sheets.append(Sheet(instance.name, instance.shown))
        _connect(instance, state, design)
    _join_buses(state)
    _build_nets(state, design)
    return design


# --- sheets -------------------------------------------------------------------------------


def _read_project(root: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Text variables and, since KiCad 10, bus aliases from the ``.kicad_pro`` file."""
    try:
        project = json.loads(root.with_suffix(".kicad_pro").read_text(encoding="utf-8"))
        variables = project.get("text_variables") or {}
        aliases = (project.get("schematic") or {}).get("bus_aliases") or {}
        return (
            {str(k): str(v) for k, v in variables.items()},
            {str(k): [str(m) for m in v] for k, v in aliases.items()},
        )
    except (OSError, ValueError, AttributeError, TypeError):
        return {}, {}


def _find_file(name: str, parent: Path, root: Path) -> Path | None:
    name = name.replace("${KIPRJMOD}", str(root.parent)).replace("\\", "/")
    for base in (parent.parent, root.parent):
        candidate = base / name
        if candidate.is_file():
            return candidate
        folder = candidate.parent
        if folder.is_dir():  # tolerate a different spelling, as Windows does
            for entry in folder.iterdir():
                if entry.name.lower() == candidate.name.lower() and entry.is_file():
                    return entry
    return None


def _open_sheets(root: Path, design: Design) -> tuple[list[_Instance], dict[str, list[str]]]:
    files: dict[Path, SheetFile] = {}

    def read(path: Path) -> SheetFile:
        key = path.resolve()
        if key not in files:
            files[key] = read_sheet(path.read_text(encoding="utf-8", errors="replace"), path.name)
        return files[key]

    def shown(path: Path) -> str:
        try:
            return Path(os.path.relpath(path, root.parent)).as_posix()
        except ValueError:  # on another drive
            return path.as_posix()

    first = read(root)
    variables, aliases = _read_project(root)
    found = [_Instance("/", root, root.name, first, f"/{first.uuid}", "", variables)]

    def descend(parent: _Instance, chain: tuple[Path, ...]) -> None:
        for sub in parent.sheet.sheets:
            file = _find_file(sub.file, parent.file, root) if sub.file else None
            name = f"{parent.name}{sub.name}/"
            if file is None:
                design.problems.append(f"sheet {name}: file {sub.file or '(none)'} is missing")
                continue
            if file.resolve() in chain:
                design.problems.append(f"sheet {name}: {sub.file} contains itself")
                continue
            try:
                sheet = read(file)
            except SchematicError as error:
                design.problems.append(str(error))
                continue
            child = _Instance(
                name=name,
                file=file,
                shown=shown(file),
                sheet=sheet,
                path=f"{parent.path}/{sub.uuid}",
                old_path=f"{parent.old_path}/{sub.uuid}",
                variables={**parent.variables, **sub.fields, "SHEETNAME": sub.name},
                fitted=parent.fitted and sub.fitted,
                in_bom=parent.in_bom and sub.in_bom,
                on_board=parent.on_board and sub.on_board,
            )
            found.append(child)
            descend(child, (*chain, file.resolve()))

    descend(found[0], (root.resolve(),))
    for sheet in files.values():
        aliases.update(sheet.bus_aliases)
    return found, aliases


# --- one sheet ----------------------------------------------------------------------------


def _connect(here: _Instance, state: _State, design: Design) -> None:
    sheet, groups = here.sheet, state.groups
    wires = [groups.new() for _ in sheet.wires]
    buses = [groups.new() for _ in sheet.buses]
    wire_lines, bus_lines = _Lines(sheet.wires), _Lines(sheet.buses)
    touching: dict[Point, list[int]] = defaultdict(list)
    bus_touching: dict[Point, list[int]] = defaultdict(list)
    for node, ends in zip(wires, sheet.wires, strict=True):
        for point in ends:
            touching[point].append(node)
    for node, ends in zip(buses, sheet.buses, strict=True):
        for point in ends:
            bus_touching[point].append(node)

    def say(text: str) -> str:
        return _say(text, here.variables)

    for point in sheet.junctions:
        _join_all(groups, [wires[i] for i in wire_lines.through(point)])
        _join_all(groups, [buses[i] for i in bus_lines.through(point)])
        touching[point] += [wires[i] for i in wire_lines.through(point)[:1]]

    for first, second in sheet.bus_entries:
        at_first, at_second = bus_lines.through(first), bus_lines.through(second)
        if at_first and at_second:
            groups.join(buses[at_first[0]], buses[at_second[0]])
        elif not at_first and not at_second:
            node = groups.new()
            touching[first].append(node)
            touching[second].append(node)

    shared: set[str] = set()
    on_wire: list[tuple[Point, int, bool]] = []
    for label in sheet.labels:
        text = say(label.text)
        node = groups.new()
        bus = parse_bus(text, state.aliases)
        strength = _STRENGTH[label.kind]
        is_bus = bus is not None or (
            bool(bus_lines.through(label.at)) and not wire_lines.through(label.at)
        )
        on_wire.append((label.at, node, is_bus))
        if is_bus:
            bus_touching[label.at].append(node)
            state.buses.append(_BusUse(node, bus, strength, here.path, shared))
            if label.kind == "hierarchical":
                state.bus_ports[here.path, text].append(node)
            continue
        touching[label.at].append(node)
        if label.kind == "global":
            shared.add(text)
            groups.join(node, state.named("", text))
            state.drivers.append(_Driver(node, strength, text, text))
        else:
            groups.join(node, state.named(here.path, text))
            state.drivers.append(_Driver(node, strength, here.name + text, text))
            if label.kind == "hierarchical":
                groups.join(node, state.named(f"port:{here.path}", text))

    placed = [at for at, _, _ in on_wire] + sheet.no_connects
    for sub in sheet.sheets:
        _connect_sheet_pins(here, sub, state, touching, bus_touching, shared)
        placed += [at for _, at in sub.pins]

    for symbol in sheet.symbols:
        library = sheet.library.get(symbol.lib_name or symbol.lib_id) or sheet.library.get(
            symbol.lib_id
        )
        if library is None:
            design.problems.append(
                f"{symbol.fields.get('Reference', '?')}: symbol {symbol.lib_id} has no drawing"
            )
            continue
        placed += _connect_symbol(here, symbol, library, state, say, touching, shared)

    # A label joins every wire that passes through it, unless something else sits on the spot.
    count = Counter(placed)
    for at, node, is_bus in on_wire:
        if count[at] == 1:
            lines, nodes = (bus_lines, buses) if is_bus else (wire_lines, wires)
            for i in lines.through(at):
                groups.join(node, nodes[i])

    for name in shared:  # a local label joins a global net of the same name on its sheet
        if (here.path, name) in state.names:
            groups.join(state.named(here.path, name), state.named("", name))

    for nodes in touching.values():
        _join_all(groups, nodes)
    for nodes in bus_touching.values():
        _join_all(groups, nodes)
    for point in sheet.no_connects:
        if touching.get(point):
            state.flagged.append(touching[point][0])
        else:
            state.flagged += [wires[i] for i in wire_lines.through(point)[:1]]


def _say(text: str, variables: dict[str, str]) -> str:
    """Fill in text variables and undo KiCad's escapes."""
    if "$" in text:
        text = _VARIABLE.sub(lambda m: variables.get(m[1], m[0]), text)
    return unescape(text)


def _join_all(groups: _Groups, nodes: list[int]) -> None:
    for node in nodes[1:]:
        groups.join(nodes[0], node)


def _connect_sheet_pins(
    here: _Instance,
    sub: SubSheet,
    state: _State,
    touching: dict[Point, list[int]],
    bus_touching: dict[Point, list[int]],
    shared: set[str],
) -> None:
    child_path = f"{here.path}/{sub.uuid}"
    variables = {**here.variables, **sub.fields, "SHEETNAME": sub.name}
    for raw, at in sub.pins:
        text = _say(raw, variables)
        node = state.groups.new()
        bus = parse_bus(text, state.aliases)
        if bus is not None or (bus_touching.get(at) and not touching.get(at)):
            bus_touching[at].append(node)
            state.buses.append(_BusUse(node, bus, _SHEET_PIN, here.path, shared))
            state.bus_ports[child_path, text].append(node)
            continue
        touching[at].append(node)
        state.groups.join(node, state.named(f"port:{child_path}", text))
        state.drivers.append(_Driver(node, _SHEET_PIN, f"{here.name}{sub.name}/{text}", text))


def _connect_symbol(
    here: _Instance,
    symbol: Symbol,
    library: LibSymbol,
    state: _State,
    say: Callable[[str], str],
    touching: dict[Point, list[int]],
    shared: set[str],
) -> list[Point]:
    """Add the pins of one symbol. Returns their positions."""
    ref, unit = symbol.fields.get("Reference", ""), symbol.unit
    if here.path in symbol.instances:
        found, unit = symbol.instances[here.path]
        ref = found or ref
    elif state.root.symbol_instances:
        path = f"{here.old_path}/{symbol.uuid}"
        found, unit = state.root.symbol_instances.get(path, (ref, unit))
        ref = found or ref
    virtual = bool(library.power) or ref.startswith("#")
    old_power_names = state.root.version < _POWER_NAMED_BY_VALUE
    value = say(symbol.fields.get("Value", ""))
    part = None if virtual else _part_for(here, symbol, library, state, ref, unit, value)

    letter = ref + _unit_letter(unit) if library.unit_count > 1 else ref

    positions = []
    for lib_pin in library.pins_of(unit, symbol.style):
        at = symbol.move(lib_pin.at)
        positions.append(at)
        name, kind = lib_pin.name, lib_pin.kind
        chosen = symbol.alternates.get(lib_pin.number)
        if chosen:
            name, kind = chosen, lib_pin.alternates.get(chosen, kind)
        for number in _numbers(lib_pin):
            node = state.groups.new()
            if kind != "no_connect":  # KiCad never connects these, whatever touches them
                touching[at].append(node)
            if kind == "power_in" and (library.power or lib_pin.hidden):
                by_value = library.power and not (old_power_names and lib_pin.hidden)
                _name_power(here, library, state, node, value if by_value else name, shared)
            if part is not None:
                x, y = at[0] / UNITS_PER_MM, at[1] / UNITS_PER_MM
                place = Place(here.name, here.shown, x, y, symbol.uuid)
                state.pins.append(
                    _DrawnPin(
                        node, part, letter, number, unescape(name), kind, lib_pin.hidden, place
                    )
                )
    return positions


def _name_power(
    here: _Instance, library: LibSymbol, state: _State, node: int, name: str, shared: set[str]
) -> None:
    name = unescape(name)
    if library.power == "local":
        state.groups.join(node, state.named(here.path, name))
        state.drivers.append(_Driver(node, _LOCAL_POWER, here.name + name, name))
    else:
        shared.add(name)
        state.groups.join(node, state.named("", name))
        state.drivers.append(_Driver(node, _POWER, name, name))


def _unit_letter(unit: int) -> str:
    """1 is A, 26 is Z and 27 is AA."""
    letters = ""
    while unit > 0:
        unit, rest = divmod(unit - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def _numbers(pin: LibPin) -> list[str]:
    """KiCad 10 can stack pins in one: ``[1-3,5]`` stands for 1, 2, 3 and 5."""
    text = pin.number
    if not (text.startswith("[") and text.endswith("]")):
        return [text]
    numbers: list[str] = []
    for piece in text[1:-1].split(","):
        match = re.fullmatch(r"\s*([^\d\s]*)(\d+)\s*-\s*([^\d\s]*)(\d+)\s*", piece)
        if match and match[1] == match[3] and int(match[2]) <= int(match[4]):
            numbers += [f"{match[1]}{i}" for i in range(int(match[2]), int(match[4]) + 1)]
        elif piece.strip():
            numbers.append(piece.strip())
    return numbers or [text]


def _part_for(
    here: _Instance,
    symbol: Symbol,
    library: LibSymbol,
    state: _State,
    ref: str,
    unit: int,
    value: str,
) -> Part:
    key = (ref, "" if ref and not ref.endswith("?") else symbol.uuid + here.path)
    if key in state.parts and (key, unit) in state.units:
        key = (ref, symbol.uuid + here.path)  # the same reference twice: keep them apart
    state.units.add((key, unit))
    if key not in state.parts:
        fields = symbol.fields
        state.parts[key] = Part(
            ref=ref,
            value=value,
            symbol=symbol.lib_id,
            footprint=fields.get("Footprint", ""),
            datasheet=fields.get("Datasheet", "").strip("~"),
            description=fields.get("Description") or library.description,
            keywords=library.keywords,
            fields=fields,
            fitted=symbol.fitted and here.fitted,
            in_bom=symbol.in_bom and here.in_bom,
            on_board=symbol.on_board and here.on_board,
            place=Place(
                here.name,
                here.shown,
                symbol.at[0] / UNITS_PER_MM,
                symbol.at[1] / UNITS_PER_MM,
                symbol.uuid,
            ),
        )
    return state.parts[key]


# --- whole design -------------------------------------------------------------------------


def _join_buses(state: _State) -> None:
    """Connect the member nets of buses, on one sheet and through sheet pins."""
    groups = state.groups
    buses: dict[int, _BusNets] = {}
    # The strongest label defines the bus; among equals, the one with the most members.
    for use in sorted(state.buses, key=lambda u: (-u.strength, -u.size)):
        if use.bus is None:
            continue
        nets = buses.setdefault(groups.find(use.node), _BusNets(use.bus.vector, use.strength))
        if not nets.by_name:
            for position, (name, _) in enumerate(use.bus.members):
                nets.by_name[name] = nets.by_position[position] = groups.new()
        for position, (name, net) in enumerate(use.bus.members):
            node = nets.by_name.get(name)
            if node is None and nets.vector and use.size == len(nets.by_position):
                node = nets.by_position[position]
            if node is None:
                continue
            if use.strength == _SHEET_PIN:
                # A sheet pin only names the bus if no label does.
                if nets.strength > _SHEET_PIN or (use.scope, net) not in state.names:
                    continue
            elif use.strength == _GLOBAL or net in use.shared:
                groups.join(node, state.named("", net))
                state.drivers.append(_Driver(node, _GLOBAL, net, net))
            groups.join(node, state.named(use.scope, net))

    # Sheet pins hand a bus to the sheet below. A plain wire may pass it on between sheets.
    passed_on: dict[int, list[int]] = defaultdict(list)
    for (path, text), ports in state.bus_ports.items():
        ends = sorted({groups.find(n) for n in ports})
        _join_bus_ends(groups, [buses[g] for g in ends if g in buses])
        if (f"port:{path}", text) in state.names:
            passed_on[groups.find(state.names[f"port:{path}", text])] += ends
    for ends in passed_on.values():
        _join_bus_ends(groups, [buses[g] for g in sorted(set(ends)) if g in buses])


def _join_bus_ends(groups: _Groups, ends: list[_BusNets]) -> None:
    for one, other in pairwise(ends):
        if one.vector and other.vector:
            for position in one.by_position.keys() & other.by_position.keys():
                groups.join(one.by_position[position], other.by_position[position])
        else:
            for name in one.by_name.keys() & other.by_name.keys():
                groups.join(one.by_name[name], other.by_name[name])


def _build_nets(state: _State, design: Design) -> None:
    find = state.groups.find
    drawn: dict[int, list[_DrawnPin]] = defaultdict(list)
    for pin in state.pins:
        drawn[find(pin.node)].append(pin)
    drivers: dict[int, list[_Driver]] = defaultdict(list)
    for driver in state.drivers:
        drivers[find(driver.node)].append(driver)
    flagged = {find(node) for node in state.flagged}

    design.parts = sorted(state.parts.values(), key=lambda part: _natural(part.ref))
    names: dict[str, int] = {}
    for group, pins in drawn.items():
        found = drivers.get(group, [])
        name = min(found, key=lambda d: d.rank).name if found else _default_name(pins)
        names[name] = names.get(name, 0) + 1
        if names[name] > 1:
            name = f"{name}_{names[name] - 1}"
        net = Net(
            name=name,
            labels=frozenset(d.text for d in found if d.strength != _SHEET_PIN),
            power_names=frozenset(d.text for d in found if d.strength in (_POWER, _LOCAL_POWER)),
        )
        design.nets.append(net)
        seen = set()
        for pin in pins:
            if (id(pin.part), pin.number) in seen:
                continue  # units may share a pin
            seen.add((id(pin.part), pin.number))
            made = Pin(
                part=pin.part,
                number=pin.number,
                name=pin.name,
                kind=pin.kind,
                net=net,
                no_connect=group in flagged and len(pins) == 1,
                hidden=pin.hidden,
                place=pin.place,
            )
            net.pins.append(made)
            pin.part.pins.append(made)
    design.nets.sort(key=lambda net: _natural(net.name))
    for part in design.parts:
        part.pins.sort(key=lambda pin: _natural(pin.number))


def _default_name(pins: list[_DrawnPin]) -> str:
    """KiCad names an unlabelled net after its best pin."""

    def pin_name(pin: _DrawnPin) -> str:
        twins = sum(p.name == pin.name for p in pins if p.part is pin.part)
        if pin.name and pin.name != pin.number:
            tail = f"{pin.name}-Pad{pin.number}" if len(pins) == 1 or twins > 1 else pin.name
        else:
            tail = f"Pad{pin.number}"
        return f"{pin.unit_ref}-{tail}"

    best = min((pin_name(p) for p in pins), key=lambda n: ("-Pad" in n, n))
    return f"{'unconnected' if len(pins) == 1 else 'Net'}-({best})"


_DIGITS = re.compile(r"(\d+)")


def _natural(text: str) -> list[tuple[int, int | str]]:
    """Sort key that puts R2 before R10."""
    return [(0, int(p)) if p.isdigit() else (1, p) for p in _DIGITS.split(text) if p]
