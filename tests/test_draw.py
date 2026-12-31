from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import drawing
from kicad_lint.draw import Box, Drawing
from kicad_lint.model import Place
from kicad_lint.read.netlister import load_schematic

ALL = Box(0, 0, 300, 300)


def drawn(tmp_path: Path, *items: str, library: str = "") -> Drawing:
    path = drawing.write(tmp_path / "test.kicad_sch", *items)
    text = path.read_text(encoding="utf-8").replace("(lib_symbols ", f"(lib_symbols {library} ")
    return Drawing(text)


def texts(svg: str) -> list[str]:
    return ["".join(node.itertext()) for node in ET.fromstring(svg).iter() if "text" in node.tag]


def lines(svg: str, css: str) -> set[str]:
    return set(re.findall(rf'<path class="{css}" d="([^"]*)"', svg))


# Pin 1 is on the left, pin 2 at the top.
CHIP = """
(symbol "test:CHIP" (symbol "CHIP_1_1"
  (rectangle (start -5 5) (end 5 -5) (fill (type background)))
  (pin input line (at -7 2 0) (length 2) (name "~{RESET}") (number "1"))
  (pin input line (at 1 7 270) (length 2) (name "A") (number "2"))
  (pin input line (at 7 0 180) (length 2) hide (name "SECRET") (number "3"))))
"""


@pytest.mark.parametrize("mirror", ["", "x", "y"])
@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_pins_are_where_the_reader_sees_them(tmp_path: Path, angle: int, mirror: str) -> None:
    chip = drawing.symbol("test:CHIP", "U1", 50, 50, angle=angle, mirror=mirror)
    svg = drawn(tmp_path, chip, library=CHIP).svg(ALL)
    path = tmp_path / "test.kicad_sch"
    path.write_text(path.read_text().replace("(lib_symbols ", f"(lib_symbols {CHIP} "))
    pins = [pin for pin in load_schematic(path).part("U1").pins if pin.name != "SECRET"]
    starts = {tuple(map(float, d[1:].split("L")[0].split())) for d in lines(svg, "k-pin")}
    assert starts == {(pin.place.x, pin.place.y) for pin in pins if pin.place}


@pytest.mark.parametrize("look", ["", "(body_style 0)", "(body_style 1)"])
def test_the_look_of_a_symbol(tmp_path: Path, look: str) -> None:
    chip = drawing.symbol("test:CHIP", "U1", 50, 50, extra=look)
    assert lines(drawn(tmp_path, chip, library=CHIP).svg(ALL), "k-pin")


def test_texts_and_escapes(tmp_path: Path) -> None:
    svg = drawn(
        tmp_path,
        drawing.symbol("test:CHIP", "U1", 50, 50, value="A<B & C"),
        drawing.label("SPI{slash}SCK", 20, 20),
        drawing.label("BUS", 20, 30, kind="global_label"),
        '(text "Two\\nlines" (at 90 90 0))',
        library=CHIP,
    ).svg(ALL, title="1 < 2")
    found = texts(svg)
    for text in ("U1", "A<B & C", "SPI/SCK", "BUS", "RESET", "Two", "lines"):
        assert text in found
    assert "SECRET" not in found
    assert '<tspan text-decoration="overline">RESET</tspan>' in svg
    assert svg.count("<title>1 &lt; 2</title>") == 1


def test_units_and_references_of_repeated_sheets(tmp_path: Path) -> None:
    dual = drawing.symbol("test:DUAL", "U1", 50, 50, unit=2)
    uuid = re.findall(r'uuid "([^"]+)"', dual)[0]
    path = drawing.write(tmp_path / "test.kicad_sch", dual)
    text = path.read_text(encoding="utf-8")
    assert "U1B" in texts(Drawing(text).svg(ALL))
    assert "U7B" in texts(Drawing(text, {uuid: "U7"}).svg(ALL))


def test_a_library_symbol_can_have_the_same_unit_twice(tmp_path: Path) -> None:
    pin = '(pin input line (at 0 {y} 0) (length 2) (name "~") (number "{y}"))'
    halves = " ".join(f'(symbol "X_1_1" {pin.format(y=y)})' for y in (4, 8))
    chip = drawing.symbol("test:X", "U1", 50, 50)
    svg = drawn(tmp_path, chip, library=f'(symbol "test:X" {halves})').svg(ALL)
    assert {"4", "8"} <= set(texts(svg))


def test_parts_that_are_not_fitted_are_crossed_out(tmp_path: Path) -> None:
    fitted = drawn(tmp_path, drawing.symbol("test:CHIP", "U1", 50, 50), library=CHIP)
    left_out = drawing.symbol("test:CHIP", "U1", 50, 50, extra="(dnp yes)")
    assert "k-dnp" not in fitted.svg(ALL)
    assert drawn(tmp_path, left_out, library=CHIP).svg(ALL).count("k-dnp") == 2


def test_marks_a_pin_and_the_wires_it_is_on(tmp_path: Path) -> None:
    sheet = drawn(
        tmp_path,
        drawing.wire(10, 10, 30, 10),
        drawing.wire(30, 10, 30, 40),
        drawing.wire(20, 10, 20, 50),
        drawing.junction(20, 10),
        drawing.wire(10, 50, 60, 50),
        drawing.wire(40, 45, 40, 60),  # only crosses
    )
    svg = sheet.svg(ALL, [Place("/", "test.kicad_sch", 10, 10)])
    assert svg.count('class="k-mark"') == 1
    assert lines(svg, "k-net") == {
        "M10 10L30 10",
        "M30 10L30 40",
        "M20 10L20 50",
        "M10 50L60 50",
    }


def test_marks_a_whole_part(tmp_path: Path) -> None:
    chip = drawing.symbol("test:CHIP", "U1", 50, 50)
    uuid = re.findall(r'uuid "([^"]+)"', chip)[0]
    sheet = drawn(tmp_path, chip, library=CHIP)
    place = Place("/", "test.kicad_sch", 50, 50, uuid)
    assert '<rect class="k-mark" x="42" y="42"' in sheet.svg(ALL, [place])
    ((window, places),) = sheet.windows([place])
    assert places == [place]
    assert window.left < 43
    assert window.right > 57


def test_windows_join_places_that_are_close(tmp_path: Path) -> None:
    sheet = drawn(tmp_path, drawing.wire(10, 10, 30, 10))
    near, next_to_it, far, further = (Place("/", "", x, 50) for x in (20, 60, 200, 400))
    found = sheet.windows([near, next_to_it, far, further])
    assert [places for _, places in found] == [[near, next_to_it], [far]]
    for window, places in found:
        assert all(window.left < p.x < window.right for p in places)
        assert 1.9 < (window.right - window.left) / (window.bottom - window.top) < 2.3


def test_only_what_is_in_the_window_is_drawn(tmp_path: Path) -> None:
    sheet = drawn(tmp_path, drawing.label("NEAR", 50, 50), drawing.label("FAR", 200, 200))
    assert texts(sheet.svg(Box(40, 40, 60, 60))) == ["NEAR"]


@pytest.mark.parametrize(
    ("middle", "end", "large", "sweep"),
    [((1, 0.5), (2, 0), 0, 0), ((1, -0.5), (2, 0), 0, 1), ((1, 5), (2, 0), 1, 0)],
)
def test_arcs(
    tmp_path: Path, middle: tuple[float, float], end: tuple[float, float], large: int, sweep: int
) -> None:
    arc = f"(arc (start 0 0) (mid {middle[0]} {middle[1]}) (end {end[0]} {end[1]}))"
    (path,) = lines(drawn(tmp_path, arc).svg(Box(-9, -9, 9, 9)), "k-note")
    assert f" 0 {large} {sweep} 2 0" in path


def test_odd_input_does_not_stop_the_drawing(tmp_path: Path) -> None:
    odd = '(text "") (polyline (pts)) (arc) (wire) (symbol) (sheet) (label "X") (what 1) (circle)'
    assert texts(drawn(tmp_path, odd).svg(Box(-9, -9, 9, 9))) == ["X"]
