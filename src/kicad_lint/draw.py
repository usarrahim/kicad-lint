"""Draws a piece of a schematic as SVG, to show where a finding is.

The colours come from classes such as ``k-wire``. ``STYLE`` has the usual ones of KiCad.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from html import escape

from .model import Place
from .read.lines import Groups, Lines
from .read.netlister import unescape
from .read.sch_file import UNITS_PER_MM
from .read.sexpr import Node, child, children, flag, parse, text_of

Point = tuple[float, float]
Move = Callable[[Point], Point]

STYLE = """
.k{background:#f5f4ef;stroke-linecap:round;stroke-linejoin:round;font-family:Arial,sans-serif}
.k-line,.k-body,.k-solid{stroke:#840000;stroke-width:.2;fill:none}
.k-body{fill:#ffffc2}.k-solid{fill:#840000}
.k-pin{stroke:#840000;stroke-width:.15;fill:none}
.k-wire{stroke:#009600;stroke-width:.2;fill:none}.k-dot{fill:#009600}
.k-bus{stroke:#000084;stroke-width:.4;fill:none}
.k-nc{stroke:#000084;stroke-width:.2;fill:none}
.k-note{stroke:#0000c2;stroke-width:.2;fill:none}
.k-sheet{stroke:#840000;stroke-width:.2;fill:#fffffa}
.k-tag{stroke:#840000;stroke-width:.2;fill:none}
.k-net{stroke:#ff9d00;stroke-width:1.3;stroke-opacity:.45;fill:none}
.k-mark{stroke:#e5004f;stroke-width:.5;fill:#e5004f;fill-opacity:.12}
.k-off{opacity:.4}.k-dnp{stroke:#dc090d;stroke-width:.3;fill:none}
.k text{stroke:none}
.t-ref,.t-val,.t-name{fill:#006464}.t-num{fill:#a90000}.t-field{fill:#840084}
.t-label{fill:#0f0f0f}.t-global,.t-sheet{fill:#840000}.t-hier{fill:#725600}.t-note{fill:#0000c2}
"""

_BACK, _NET, _BODY, _LINES, _TEXT, _MARKS = range(6)
_FONT = 1.32
"""Size of the font compared with the letter height that KiCad stores."""
_LETTER = 0.93
"""Width of an average letter compared with its height."""
_RIGHT, _DOWN, _UP = (1.0, 0.0), (0.0, 1.0), (0.0, -1.0)
_MARKUP = re.compile(r"([~_^])\{([^{}]*)\}")


@dataclass(frozen=True, slots=True)
class Box:
    left: float
    top: float
    right: float
    bottom: float

    @classmethod
    def around(cls, points: Iterable[Point]) -> Box:
        xs, ys = zip(*points, strict=True)
        return cls(min(xs), min(ys), max(xs), max(ys))

    def grown(self, by: float) -> Box:
        return Box(self.left - by, self.top - by, self.right + by, self.bottom + by)

    def touches(self, other: Box) -> bool:
        return (
            self.left <= other.right
            and other.left <= self.right
            and self.top <= other.bottom
            and other.top <= self.bottom
        )

    def holds(self, point: Point) -> bool:
        return self.left <= point[0] <= self.right and self.top <= point[1] <= self.bottom


@dataclass(frozen=True, slots=True)
class _Shape:
    layer: int
    box: Box
    svg: str


class Drawing:
    """One sheet file. ``refs`` gives the references of the symbols on this sheet by their id."""

    def __init__(self, text: str, refs: Mapping[str, str] | None = None) -> None:
        root = parse(text)
        self._refs = refs or {}
        self._shapes: list[_Shape] = []
        self._bodies: dict[str, Box] = {}
        self._origins: dict[str, Point] = {}
        self._wires: list[tuple[Point, Point]] = []
        self._junctions: list[Point] = []
        self._library = {
            str(symbol[1]): symbol
            for symbol in children(child(root, "lib_symbols") or [], "symbol")
        }
        for node in root[1:]:
            if isinstance(node, list) and node:
                self._draw(node)

    def svg(self, window: Box, marks: Sequence[Place] = (), title: str = "") -> str:
        """The part of the sheet inside the window, with marks at the given places."""
        shapes = [shape for shape in self._shapes if shape.box.touches(window)]
        shapes += [shape for place in marks for shape in self._mark(place)]
        shapes.sort(key=lambda shape: shape.layer)
        width, height = window.right - window.left, window.bottom - window.top
        view = " ".join(map(_n, (window.left, window.top, width, height)))
        name = f"<title>{escape(title)}</title>" if title else ""
        body = "".join(dict.fromkeys(shape.svg for shape in shapes))
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" class="k" viewBox="{view}" role="img">'
            f"{name}{body}</svg>"
        )

    def windows(self, places: Sequence[Place], most: int = 2) -> list[tuple[Box, list[Place]]]:
        """Pieces of the sheet that show the places. Places close together share one."""
        groups: list[tuple[Box, list[Place]]] = []
        for place in places:
            box = self._extent(place)
            for i, (other, members) in enumerate(groups):
                both = Box.around(
                    [
                        (box.left, box.top),
                        (box.right, box.bottom),
                        (other.left, other.top),
                        (other.right, other.bottom),
                    ]
                )
                if both.right - both.left <= 90 and both.bottom - both.top <= 50:
                    groups[i] = both, [*members, place]
                    break
            else:
                groups.append((box, [place]))
        return [(_comfortable(box), members) for box, members in groups[:most]]

    # --- marks ---

    def _extent(self, place: Place) -> Box:
        if self._is_part(place) and place.uuid in self._bodies:
            return self._bodies[place.uuid]
        return Box(place.x, place.y, place.x, place.y).grown(3)

    def _is_part(self, place: Place) -> bool:
        """Whether the place is a whole symbol and not one of its pins."""
        origin = self._origins.get(place.uuid)
        return origin is not None and _near(origin, (place.x, place.y))

    def _mark(self, place: Place) -> Iterator[_Shape]:
        at = (place.x, place.y)
        if self._is_part(place) and place.uuid in self._bodies:
            box = self._bodies[place.uuid].grown(1)
            svg = _tag(
                "rect",
                "k-mark",
                x=box.left,
                y=box.top,
                width=box.right - box.left,
                height=box.bottom - box.top,
                rx=1.2,
            )
            yield _Shape(_MARKS, box, svg)
            return
        for start, end in self._net_at(at):
            yield _Shape(_NET, Box.around((start, end)), _line("k-net", [start, end]))
        yield _Shape(
            _MARKS,
            Box(*at, *at).grown(1.6),
            _tag("circle", "k-mark", cx=at[0], cy=at[1], r=1.6),
        )

    def _net_at(self, point: Point) -> list[tuple[Point, Point]]:
        """The wires that lead away from a point, as far as they are drawn."""
        lines, groups = self._joined
        nets = {groups.find(wire) for wire in lines.through(_exact(point))}
        return [ends for wire, ends in enumerate(self._wires) if groups.find(wire) in nets]

    @cached_property
    def _joined(self) -> tuple[Lines, Groups]:
        """All wires, and the groups of those that touch each other."""
        lines, groups = Lines([(_exact(a), _exact(b)) for a, b in self._wires]), Groups()
        for _ in self._wires:
            groups.new()
        for point in {end for ends in self._wires for end in ends}.union(self._junctions):
            first, *others = lines.through(_exact(point)) or [0]
            for other in others:
                groups.join(first, other)
        return lines, groups

    # --- things on the sheet ---

    def _draw(self, node: Node) -> None:
        tag = node[0]
        if tag in ("wire", "bus"):
            points = _points(node)
            if len(points) >= 2:
                if tag == "wire":
                    self._wires.append((points[0], points[-1]))
                self._add(_LINES, points, _line(f"k-{tag}", points))
        elif tag == "junction":
            at = _at(node)
            self._junctions.append(at)
            self._add(_LINES, [at], _tag("circle", "k-dot", cx=at[0], cy=at[1], r=0.45))
        elif tag == "no_connect":
            x, y = _at(node)
            cross = f"M{_n(x - 0.6)} {_n(y - 0.6)}l1.2 1.2m0-1.2l-1.2 1.2"
            self._add(_LINES, [(x, y)], f'<path class="k-nc" d="{cross}"/>')
        elif tag == "bus_entry":
            x, y = _at(node)
            dx, dy = _pair(child(node, "size") or ["size", "0", "0"])
            ends = [(x, y), (x + dx, y + dy)]
            self._add(_LINES, ends, _line("k-wire", ends))
        elif tag in ("label", "global_label", "hierarchical_label"):
            self._draw_label(node)
        elif tag == "symbol":
            self._draw_symbol(node)
        elif tag == "sheet":
            self._draw_sheet(node)
        elif tag == "text":
            self._write("t-note", unescape(str(node[1])), node, _at(node), _upwards)
        elif tag in ("polyline", "rectangle", "circle", "arc", "bezier"):
            self._draw_shape(node, _identity, "k-note")

    def _add(self, layer: int, points: Iterable[Point], svg: str, margin: float = 0.7) -> None:
        self._shapes.append(_Shape(layer, Box.around(points).grown(margin), svg))

    def _draw_label(self, node: Node) -> None:
        kind, text, at, angle = node[0], unescape(str(node[1])), _at(node), _angle(node)
        size = _size(node)
        along = (math.cos(math.radians(angle)), -math.sin(math.radians(angle)))
        along = (round(along[0]), round(along[1]))
        if kind == "label":
            up = (0.0, -1.0) if along[1] == 0 else (-1.0, 0.0)
            spot = (at[0] + up[0] * 0.4 + along[0] * 0.2, at[1] + up[1] * 0.4 + along[1] * 0.2)
            self._put("t-label", text, spot, size, along, _minus(up), "left", "bottom")
            return
        shape, width = text_of(node, "shape"), _width(text, size)
        half = size * 0.8
        if kind == "hierarchical_label":
            tip = size
            outline = _pointed(
                tip,
                half * 0.7,
                shape in ("output", "bidirectional", "tri_state"),
                shape in ("input", "bidirectional", "tri_state"),
            )
            start, css = tip + size * 0.3, "t-hier"
        else:
            into = shape in ("input", "bidirectional", "tri_state")
            out = shape in ("output", "bidirectional", "tri_state")
            start = half * 1.2 if into else size * 0.5
            full = start + width + (half * 1.2 if out else size * 0.5)
            outline, css = _pointed(full, half, out, into), "t-global"
        side = (-along[1], along[0])
        turned = [
            (at[0] + along[0] * u + side[0] * v, at[1] + along[1] * u + side[1] * v)
            for u, v in outline
        ]
        self._add(_LINES, turned, _line("k-tag", turned, closed=True))
        spot = (at[0] + along[0] * start, at[1] + along[1] * start)
        down = _DOWN if along[1] == 0 else _RIGHT
        self._put(css, text, spot, size, along, down, "left", "center", width)

    def _draw_sheet(self, node: Node) -> None:
        x, y = _at(node)
        width, height = _pair(child(node, "size") or ["size", "0", "0"])
        corners = [(x, y), (x + width, y + height)]
        self._add(_BACK, corners, _tag("rect", "k-sheet", x=x, y=y, width=width, height=height))
        for prop in children(node, "property"):
            name, text = _field(prop)
            if name in ("Sheetname", "Sheet name", "Sheetfile", "Sheet file"):
                css = "t-sheet"
                if "file" in name:
                    text, css = f"File: {text}", "t-hier"
                self._write(css, unescape(text), prop, _at(prop), _upwards)
        for pin in children(node, "pin"):
            at, angle = _at(pin), _angle(pin)
            # The angle points out of the sheet. The text goes inside.
            inward = (-round(math.cos(math.radians(angle))), round(math.sin(math.radians(angle))))
            size = _size(pin)
            half = size * 0.5
            side = (-inward[1], inward[0])
            outline = [
                (at[0] + inward[0] * u + side[0] * v, at[1] + inward[1] * u + side[1] * v)
                for u, v in _pointed(size, half, True, True)
            ]
            self._add(_LINES, outline, _line("k-tag", outline, closed=True))
            spot = (at[0] + inward[0] * size * 1.3, at[1] + inward[1] * size * 1.3)
            down = _DOWN if inward[1] == 0 else _RIGHT
            text = unescape(str(pin[1]))
            self._put("t-hier", text, spot, size, inward, down, "left", "center")

    # --- symbols ---

    def _draw_symbol(self, node: Node) -> None:
        library = self._library.get(text_of(node, "lib_name") or text_of(node, "lib_id"))
        uuid, at = text_of(node, "uuid"), _at(node)
        move = _placement(at, _angle(node), text_of(node, "mirror"))
        fields = dict(_field(prop) for prop in children(node, "property"))
        ref, unit = self._reference(node, uuid, fields.get("Reference", ""))
        self._origins[uuid] = at
        first = len(self._shapes)
        corners: list[Point] = []
        if library is not None:
            units = [(_unit(str(body[1])), body) for body in children(library, "symbol")]
            style = text_of(node, "body_style") or text_of(node, "convert", "1")
            if len({number for (number, _), _ in units if number}) > 1 and ref[-1:].isdigit():
                ref += _letters(unit)
            for (number, of_style), body in units:
                if number in (0, unit) and of_style in (0, int(style) if style.isdigit() else 1):
                    corners += self._draw_body(body, library, node, move)
        for prop in children(node, "property"):
            name, text = _field(prop)
            if _is_hidden(prop) or not text.strip("~ "):
                continue
            text = ref if name == "Reference" else text
            css = {"Reference": "t-ref", "Value": "t-val"}.get(name, "t-field")
            self._write(css, unescape(_filled(text, fields)), prop, _at(prop), _turning(move))
        self._bodies[uuid] = Box.around(corners or [at])
        if flag(node, "dnp"):
            for number, shape in enumerate(self._shapes[first:], first):
                pale = f'<g class="k-off">{shape.svg}</g>'
                self._shapes[number] = _Shape(shape.layer, shape.box, pale)
            box = self._bodies[uuid]
            for ends in (
                [(box.left, box.top), (box.right, box.bottom)],
                [(box.left, box.bottom), (box.right, box.top)],
            ):
                self._add(_TEXT, ends, _line("k-dnp", ends))

    def _reference(self, node: Node, uuid: str, text: str) -> tuple[str, int]:
        """The reference and the unit. A sheet that is used twice has several of them."""
        ref = self._refs.get(uuid, text)
        unit = int(text_of(node, "unit", "1") or 1)
        for project in children(child(node, "instances") or [], "project"):
            for path in children(project, "path"):
                if text_of(path, "reference") == ref:
                    return ref, int(text_of(path, "unit", str(unit)) or unit)
        return ref, unit

    def _draw_body(self, body: Node, library: Node, symbol: Node, move: Move) -> list[Point]:
        """Draw one unit. Returns the corners of what was drawn."""
        chosen = {
            str(pin[1]): text_of(pin, "alternate")
            for pin in children(symbol, "pin")
            if child(pin, "alternate")
        }
        offset = _number(text_of(child(library, "pin_names") or [], "offset", "0.508"))
        with_names = not _is_hidden(child(library, "pin_names") or [])
        with_numbers = not _is_hidden(child(library, "pin_numbers") or [])
        corners: list[Point] = []
        for node in body[2:]:
            if not isinstance(node, list) or not node:
                continue
            if node[0] == "pin":
                if not _is_hidden(node):
                    name = chosen.get(text_of(node, "number")) or text_of(node, "name")
                    corners += self._draw_pin(node, name, offset, with_names, with_numbers, move)
            elif node[0] == "text":
                self._write("t-ref", unescape(str(node[1])), node, move(_at(node)), _turning(move))
            else:
                corners += self._draw_shape(node, move, "k-line")
        return corners

    def _draw_pin(
        self, node: Node, name: str, offset: float, names: bool, numbers: bool, move: Move
    ) -> list[Point]:
        x, y = _at(node)
        length, angle = _number(text_of(node, "length", "0")), math.radians(_angle(node))
        dx, dy = round(math.cos(angle)), round(math.sin(angle))
        tip, end = move((x, y)), move((x + dx * length, y + dy * length))
        inside = move((x + dx * (length + 1), y + dy * (length + 1)))
        along = (round(inside[0] - end[0]), round(inside[1] - end[1]))
        if "inverted" in str(node[2]):
            middle = (end[0] - along[0] * 0.6, end[1] - along[1] * 0.6)
            circle = _tag("circle", "k-pin", cx=middle[0], cy=middle[1], r=0.6)
            self._add(_LINES, [middle], circle)
            end = (end[0] - along[0] * 1.2, end[1] - along[1] * 1.2)
        if length:
            self._add(_LINES, [tip, end], _line("k-pin", [tip, end]))
        down, reading = (_DOWN, _RIGHT) if along[1] == 0 else (_RIGHT, _UP)
        middle = ((tip[0] + end[0]) / 2, (tip[1] + end[1]) / 2)
        above = (middle[0] - down[0] * 0.35, middle[1] - down[1] * 0.35)
        number = text_of(node, "number")
        if numbers and number and length:
            size = _size(child(node, "number") or [])
            self._put("t-num", number, above, size, reading, down, "center", "bottom")
        name = unescape(name)
        if names and name.strip("~ "):
            size = _size(child(node, "name") or [])
            if offset:
                spot = (end[0] + along[0] * offset, end[1] + along[1] * offset)
                self._put("t-name", name, spot, size, along, down, "left", "center")
            else:
                below = (middle[0] + down[0] * 0.35, middle[1] + down[1] * 0.35)
                self._put("t-name", name, below, size, reading, down, "center", "top")
        return [tip, end]

    def _draw_shape(self, node: Node, move: Move, css: str) -> list[Point]:
        """A line, box, circle or arc. Returns points that enclose it."""
        tag = node[0]
        fill = text_of(child(node, "fill") or [], "type")
        if css == "k-line":
            css = {"background": "k-body", "outline": "k-solid"}.get(fill, css)
        layer = _BODY if css == "k-body" else _LINES
        style = _own_look(node)
        if tag == "rectangle":
            box = Box.around([move(_pair(child(node, end) or [])) for end in ("start", "end")])
            points = [(box.left, box.top), (box.right, box.bottom)]
            svg = _tag(
                "rect",
                css,
                x=box.left,
                y=box.top,
                width=box.right - box.left,
                height=box.bottom - box.top,
                style=style,
            )
        elif tag == "circle":
            radius = _number(text_of(node, "radius", "0"))
            x, y = move(_pair(child(node, "center") or []))
            points = [(x - radius, y - radius), (x + radius, y + radius)]
            svg = _tag("circle", css, cx=x, cy=y, r=radius, style=style)
        elif tag == "arc":
            start, middle, end = (
                move(_pair(child(node, name) or [])) for name in ("start", "mid", "end")
            )
            points = [start, middle, end]
            svg = _tag("path", css, d=_arc(start, middle, end), style=style)
        elif tag in ("polyline", "bezier"):
            points = [move(point) for point in _points(node)]
            if len(points) < 2:
                return []
            svg = _line(css, points, curved=tag == "bezier" and len(points) == 4, style=style)
        else:
            return []
        self._add(layer, points, svg)
        return points

    # --- text ---

    def _write(self, css: str, text: str, node: Node, at: Point, turn: Move) -> None:
        """A text or a field with the size and alignment that its node gives."""
        if not text.strip():
            return
        if _angle(node) % 180 == 90:
            along, down = turn((0.0, 1.0)), turn((1.0, 0.0))
        else:
            along, down = turn((1.0, 0.0)), turn((0.0, -1.0))
        words = [str(word) for word in (child(child(node, "effects") or [], "justify") or [])[1:]]
        across = next((word for word in words if word in ("left", "right")), "center")
        upwards = next((word for word in words if word in ("top", "bottom")), "center")
        self._put(css, text, at, _size(node), along, down, across, upwards)

    def _put(
        self,
        css: str,
        text: str,
        at: Point,
        size: float,
        along: Point,
        down: Point,
        across: str,
        upwards: str,
        width: float | None = None,
    ) -> None:
        """Write text that runs ``along``. Text never stands on its head."""
        upright = along[0] == 0
        flipped = along == (0, 1) if upright else along == (-1, 0)
        upside_down = down != ((1, 0) if upright else (0, 1))
        anchor = {"left": "start", "center": "middle", "right": "end"}[across]
        if flipped and anchor != "middle":
            anchor = "end" if anchor == "start" else "start"
        if upside_down and upwards != "center":
            upwards = "bottom" if upwards == "top" else "top"
        lines = text.split("\n")
        step = size * 1.62
        first = {"top": size, "center": size / 2, "bottom": 0.0}[upwards]
        first -= step * (len(lines) - 1) * {"top": 0, "center": 0.5, "bottom": 1}[upwards]
        x, y = _n(at[0]), _n(at[1])
        turn = f' transform="rotate(-90 {x} {y})"' if upright else ""
        fixed = f' textLength="{_n(width)}" lengthAdjust="spacingAndGlyphs"' if width else ""
        for number, line in enumerate(lines):
            if not line.strip():
                continue
            shift = first + number * step
            start = (0.0, 0.5, 1.0)[("start", "middle", "end").index(anchor)]
            long = width or _width(line, size)
            ends = [
                (long * (part - start), shift - size * height) for part, height in ((0, 1), (1, 0))
            ]
            box = [(at[0] + v, at[1] - u) if upright else (at[0] + u, at[1] + v) for u, v in ends]
            self._add(
                _TEXT,
                box,
                f'<text class="{css}" x="{x}" y="{_n(at[1] + shift)}"'
                f' font-size="{_n(size * _FONT)}"'
                f' text-anchor="{anchor}"{fixed}{turn}>{_with_markup(line)}</text>',
            )


# --- reading values -----------------------------------------------------------------------


def _number(text: object) -> float:
    try:
        return float(str(text))
    except ValueError:
        return 0.0


def _pair(node: Node) -> Point:
    return (_number(node[1]), _number(node[2])) if len(node) > 2 else (0.0, 0.0)


def _at(node: Node) -> Point:
    return _pair(child(node, "at") or [])


def _angle(node: Node) -> float:
    at = child(node, "at") or []
    angle = _number(at[3]) if len(at) > 3 else 0.0
    return (angle / 10 if abs(angle) >= 360 else angle) % 360  # old files count tenths of a degree


def _points(node: Node) -> list[Point]:
    return [_pair(point) for point in children(child(node, "pts") or [], "xy")]


def _size(node: Node) -> float:
    font = child(child(node, "effects") or [], "font") or []
    return _pair(child(font, "size") or [])[0] or 1.27


def _field(node: Node) -> tuple[str, str]:
    """Name and value of a property. New files may have the word ``private`` before the name."""
    values = [str(value) for value in node[1:] if isinstance(value, str) and value != "private"]
    name, text, *_ = [*values, "", ""]
    return name, text


def _is_hidden(node: Node) -> bool:
    return flag(node, "hide") or flag(child(node, "effects") or [], "hide")


def _unit(name: str) -> tuple[int, int]:
    """``LM358_2_1`` is unit 2 in style 1."""
    _, unit, style = name.rsplit("_", 2) if name.count("_") >= 2 else ("", "0", "0")
    return (int(unit), int(style)) if unit.isdigit() and style.isdigit() else (0, 0)


def _letters(unit: int) -> str:
    text = ""
    while unit > 0:
        unit, rest = divmod(unit - 1, 26)
        text = chr(65 + rest) + text
    return text


def _filled(text: str, fields: Mapping[str, str]) -> str:
    known = {name.upper(): value for name, value in fields.items()}
    return re.sub(r"\$\{([^${}]+)\}", lambda m: known.get(m[1].upper(), m[0]), text)


# --- geometry -----------------------------------------------------------------------------


def _identity(point: Point) -> Point:
    return point


def _upwards(point: Point) -> Point:
    """Sheets count downwards, symbols count upwards."""
    return point[0], -point[1]


def _placement(at: Point, angle: float, mirror: str) -> Move:
    """How a symbol turns its own positions into positions on the sheet."""

    def move(point: Point) -> Point:
        x, y = point[0], -point[1]
        if angle == 90:
            x, y = y, -x
        elif angle == 180:
            x, y = -x, -y
        elif angle == 270:
            x, y = -y, x
        if mirror == "x":
            y = -y
        elif mirror == "y":
            x = -x
        return at[0] + x, at[1] + y

    return move


def _turning(move: Move) -> Move:
    """What a placement does to a direction."""
    x, y = move((0.0, 0.0))

    def turn(direction: Point) -> Point:
        end = move(direction)
        return round(end[0] - x), round(end[1] - y)

    return turn


def _minus(point: Point) -> Point:
    return -point[0], -point[1]


def _near(a: Point, b: Point) -> bool:
    return abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) < 0.01


def _exact(point: Point) -> tuple[int, int]:
    return round(point[0] * UNITS_PER_MM), round(point[1] * UNITS_PER_MM)


def _comfortable(box: Box) -> Box:
    """The box with some room around it. All of them have about the same shape."""
    width = max(box.right - box.left + 30, 90)
    height = max(box.bottom - box.top + 24, width * 0.45)
    width = max(width, height * 2)
    x, y = (box.left + box.right) / 2, (box.top + box.bottom) / 2
    return Box(x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def _pointed(length: float, half: float, end: bool, start: bool) -> list[Point]:
    """A flag from 0 to ``length``. Each end can be a point instead of a straight side."""
    left = [(half, -half), (0.0, 0.0), (half, half)] if start else [(0.0, -half), (0.0, half)]
    right = (
        [(length - half, half), (length, 0.0), (length - half, -half)]
        if end
        else [(length, half), (length, -half)]
    )
    return [*left, *right]


def _arc(start: Point, middle: Point, end: Point) -> str:
    """The SVG path of the arc through three points."""
    (x1, y1), (x2, y2), (x3, y3) = start, middle, end
    turn = (x2 - x1) * (y3 - y1) - (y2 - y1) * (x3 - x1)
    line = f"M{_n(x1)} {_n(y1)}"
    if abs(turn) < 1e-6:
        return f"{line}L{_n(x3)} {_n(y3)}"
    a, b, c = math.dist(middle, end), math.dist(start, end), math.dist(start, middle)
    radius = a * b * c / (2 * abs(turn))
    # The angle at the middle point tells whether the arc is more than half a circle.
    large = int(a * a + c * c > b * b)
    return f"{line}A{_n(radius)} {_n(radius)} 0 {large} {int(turn > 0)} {_n(x3)} {_n(y3)}"


# --- writing SVG --------------------------------------------------------------------------


def _n(number: float) -> str:
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _tag(name: str, css: str, style: str = "", **values: float | str) -> str:
    text = "".join(
        f' {key}="{_n(value) if isinstance(value, float | int) else value}"'
        for key, value in values.items()
    )
    look = f' style="{style}"' if style else ""
    return f'<{name} class="{css}"{text}{look}/>'


def _line(
    css: str, points: Sequence[Point], closed: bool = False, curved: bool = False, style: str = ""
) -> str:
    spots = [f"{_n(x)} {_n(y)}" for x, y in points]
    path = f"M{spots[0]}{'C' if curved else 'L'}{' '.join(spots[1:])}{'z' if closed else ''}"
    return _tag("path", css, style, d=path)


def _own_look(node: Node) -> str:
    """Line width and colours, if the designer chose them."""
    stroke, fill = child(node, "stroke") or [], child(node, "fill") or []
    look = []
    width = _number(text_of(stroke, "width", "0"))
    if width > 0:
        look.append(f"stroke-width:{_n(width)}")
    if color := _color(child(stroke, "color")):
        look.append(f"stroke:{color}")
    if text_of(stroke, "type") in ("dash", "dot", "dash_dot", "dash_dot_dot"):
        look.append("stroke-dasharray:1 .7")
    if text_of(fill, "type") == "color" and (color := _color(child(fill, "color"))):
        look.append(f"fill:{color}")
    return ";".join(look)


def _color(node: Node | None) -> str:
    if node is None or len(node) < 5 or not _number(node[4]):
        return ""
    return f"rgb({node[1]} {node[2]} {node[3]}/{node[4]})"


def _width(text: str, size: float) -> float:
    return len(_MARKUP.sub(r"\2", text)) * size * _LETTER


def _with_markup(text: str) -> str:
    """``~{RESET}`` gets a line above, ``V_{CC}`` small letters."""
    parts, done = [], 0
    for found in _MARKUP.finditer(text):
        parts.append(escape(text[done : found.start()]))
        look = {
            "~": 'text-decoration="overline"',
            "_": 'font-size="70%" baseline-shift="-15%"',
            "^": 'font-size="70%" baseline-shift="35%"',
        }[found[1]]
        parts.append(f"<tspan {look}>{escape(found[2])}</tspan>")
        done = found.end()
    return "".join([*parts, escape(text[done:])])
