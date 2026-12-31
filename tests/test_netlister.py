"""Connection rules. Every expected result below was produced by kicad-cli 10.0.7."""

import json
import re

import pytest

from drawing import (
    bus_entry,
    junction,
    label,
    no_connect,
    resistor,
    sheet,
    symbol,
    uid,
    wire,
    write,
)
from kicad_lint.read.netlister import load_schematic
from kicad_lint.read.sch_file import SchematicError


def connections(path):
    """Nets with more than one pin, or with a name somebody wrote."""
    return {
        net.name: " ".join(sorted(f"{p.part.ref}.{p.number}" for p in net.pins))
        for net in load_schematic(path).nets
        if not net.name.startswith("unconnected")
    }


CASES = {
    "a label anywhere on a wire names it": (
        [
            resistor("R1", 50, 50),
            wire(50, 50, 80, 50),
            label("A", 60, 50),
            resistor("R2", 100, 50),
            label("A", 100, 50),
        ],
        {"/A": "R1.1 R2.1"},
    ),
    "a wire end on another wire needs a junction": (
        [
            resistor("R1", 50, 50),
            wire(50, 50, 80, 50),
            wire(65, 50, 65, 40),
            resistor("R2", 65, 32.38),
        ],
        {},
    ),
    "a junction joins them": (
        [
            resistor("R1", 50, 50),
            wire(50, 50, 80, 50),
            wire(65, 50, 65, 40),
            junction(65, 50),
            resistor("R2", 65, 32.38),
        ],
        {"Net-(R1-Pad1)": "R1.1 R2.2"},
    ),
    "a pin on the middle of a wire is not connected": (
        [resistor("R1", 50, 50), wire(50, 50, 80, 50), resistor("R2", 65, 50)],
        {},
    ),
    "crossing wires are separate": (
        [
            resistor("R1", 50, 50),
            wire(50, 50, 80, 50),
            wire(65, 40, 65, 60),
            resistor("R2", 65, 32.38),
        ],
        {},
    ),
    "a label on a crossing joins both wires": (
        [
            resistor("R1", 50, 50),
            wire(50, 50, 80, 50),
            wire(65, 40, 65, 60),
            resistor("R2", 65, 32.38),
            label("A", 65, 50),
        ],
        {"/A": "R1.1 R2.2"},
    ),
    "a label that sits on a pin does not reach the wire below": (
        [
            resistor("R1", 50, 50),
            wire(50, 50, 80, 50),
            resistor("R2", 65, 50),
            label("A", 65, 50),
            resistor("R3", 100, 50),
            label("A", 100, 50),
        ],
        {"/A": "R2.1 R3.1"},
    ),
    "overlapping wires need a common end": (
        [
            resistor("R1", 50, 50),
            wire(50, 50, 70, 50),
            wire(60, 50, 90, 50),
            resistor("R2", 90, 50),
        ],
        {},
    ),
    "two pins on one spot are connected": (
        [resistor("R1", 50, 50), resistor("R2", 50, 42.38)],
        {"Net-(R1-Pad1)": "R1.1 R2.2"},
    ),
    "a local label joins a power symbol of the same name": (
        [
            resistor("R1", 50, 50),
            label("VCC", 50, 50),
            resistor("R2", 80, 50),
            symbol("power:VCC", "#PWR1", 80, 50),
        ],
        {"VCC": "R1.1 R2.1"},
    ),
    "a local label joins a global label of the same name": (
        [
            resistor("R1", 50, 50),
            label("X", 50, 50),
            resistor("R2", 80, 50),
            label("X", 80, 50, "global_label"),
        ],
        {"X": "R1.1 R2.1"},
    ),
    "names are case sensitive": (
        [
            resistor("R1", 50, 50),
            label("sda", 50, 50),
            resistor("R2", 80, 50),
            label("SDA", 80, 50),
        ],
        {"/sda": "R1.1", "/SDA": "R2.1"},
    ),
    "the value of a power symbol names the net": (
        [
            resistor("R1", 50, 50),
            symbol("power:VCC", "#PWR1", 50, 50, value="+5V"),
            resistor("R2", 80, 50),
            symbol("power:VCC", "#PWR2", 80, 50),
        ],
        {"+5V": "R1.1", "VCC": "R2.1"},
    ),
    "hidden supply pins connect by name": (
        [
            symbol("test:HIDDEN", "U1", 100, 100),
            resistor("R1", 50, 50),
            symbol("power:VCC", "#PWR1", 50, 50),
            resistor("R2", 80, 50),
            label("GND", 80, 50, "global_label"),
        ],
        {"VCC": "R1.1 U1.8", "GND": "R2.1 U1.4"},
    ),
    "a bus entry does not join the wires of a bus": (
        [
            wire(100, 40, 100, 60, "bus"),
            label("D[0..1]", 100, 60),
            resistor("R1", 90, 42.46),
            wire(90, 42.46, 97.46, 42.46),
            label("D0", 92, 42.46),
            bus_entry(97.46, 42.46),
            resistor("R2", 80, 52.46),
            wire(80, 52.46, 97.46, 52.46),
            label("D1", 92, 52.46),
            bus_entry(97.46, 52.46),
        ],
        {"/D0": "R1.1", "/D1": "R2.1"},
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_connection_rules(name, tmp_path):
    items, expected = CASES[name]
    assert connections(write(tmp_path / "t.kicad_sch", *items)) == expected


@pytest.mark.parametrize(
    ("angle", "mirror", "x", "y"),
    [
        (0, "", 50, 46.19),
        (90, "", 46.19, 50),
        (180, "", 50, 53.81),
        (270, "", 53.81, 50),
        (0, "x", 50, 53.81),
        (90, "y", 53.81, 50),
        (90, "x", 46.19, 50),
    ],
)
def test_rotated_and_mirrored_symbols(angle, mirror, x, y, tmp_path):
    part = symbol("Device:R", "R1", 50, 50, angle=angle, mirror=mirror)
    design = load_schematic(write(tmp_path / "t.kicad_sch", part, label("P1", x, y)))
    pin = design.part("R1").pins[0]
    assert pin.number == "1"
    assert pin.net.title == "P1"
    assert (pin.place.x, pin.place.y) == (x, y)


def test_old_power_symbols_use_the_pin_name(tmp_path):
    """Before KiCad 8 the hidden pin named the net, even if the value said something else."""
    items = [
        resistor("R1", 50, 50),
        symbol("power:VCC", "#PWR1", 50, 50, value="+5V"),
        resistor("R2", 80, 50),
        label("VCC", 80, 50),
    ]
    old = connections(write(tmp_path / "old.kicad_sch", *items, version=20230121))
    new = connections(write(tmp_path / "new.kicad_sch", *items, version=20231120))
    assert old == {"VCC": "R1.1 R2.1"}
    assert new == {"+5V": "R1.1", "/VCC": "R2.1"}


def test_a_power_symbol_without_a_name_connects_nothing(tmp_path):
    path = write(
        tmp_path / "a.kicad_sch",
        symbol("power:VCC", "#PWR1", 50, 50, value="~"),
        resistor("R1", 50, 50),
        symbol("power:VCC", "#PWR2", 80, 50, value="~"),
        resistor("R2", 80, 50),
    )
    assert connections(path) == {}


def test_kicad_6_keeps_values_in_the_root_file(tmp_path):
    drawn = resistor("R?", 50, 50, value="1k").replace("(instances", "(ignored")
    uuid = re.search(r'\(uuid "([^"]+)"\)', drawn)[1]
    row = '(path "/{1}/{2}" (reference "R{0}") (unit 1) (value "{0}k7") (footprint "Lib:R{0}"))'
    path = write(
        tmp_path / "a.kicad_sch",
        sheet("One", "b.kicad_sch", {}, "s1"),
        sheet("Two", "b.kicad_sch", {}, "s2"),
        f"(symbol_instances {row.format(3, 's1', uuid)} {row.format(4, 's2', uuid)})",
        version=20211123,
    )
    write(tmp_path / "b.kicad_sch", drawn, version=20211123)
    parts = load_schematic(path).parts
    assert [(p.ref, p.value, p.footprint) for p in parts] == [
        ("R3", "3k7", "Lib:R3"),
        ("R4", "4k7", "Lib:R4"),
    ]


def test_the_symbol_replaces_a_value_that_only_the_simulator_knows(tmp_path):
    path = write(
        tmp_path / "a.kicad_sch",
        resistor("R1", 50, 50, value="${SIM.PARAMS}"),
        resistor("R2", 70, 50, value="1k"),
    )
    assert [part.value for part in load_schematic(path).parts] == ["R", "1k"]


def test_no_connect_pins_and_flags(tmp_path):
    design = load_schematic(
        write(
            tmp_path / "t.kicad_sch",
            symbol("test:NC", "U1", 50, 50),  # an NC pin and an input on the same spot
            resistor("R1", 50, 50),
            resistor("R2", 80, 50),
            no_connect(80, 50),
        )
    )
    unused, used = design.part("U1").pins
    assert (unused.kind, len(unused.net.pins)) == ("no_connect", 1)
    assert len(used.net.pins) == 2
    assert design.part("R2").pins[0].no_connect
    assert not design.part("R2").pins[1].no_connect


def test_units_of_one_symbol_become_one_part(tmp_path):
    design = load_schematic(
        write(
            tmp_path / "t.kicad_sch",
            symbol("test:DUAL", "U1", 50, 50, unit=1),
            symbol("test:DUAL", "U1", 80, 50, unit=2),
            symbol("test:DUAL", "U1", 110, 50, unit=3),
        )
    )
    assert [pin.number for pin in design.part("U1").pins] == ["1", "7", "8"]
    assert design.part("U1").pins[1].net.name == "unconnected-(U1B-Pad7)"


@pytest.mark.parametrize("look", ["", "(body_style 0)", "(body_style 1)", "(convert 1)"])
def test_the_look_of_a_symbol(look, tmp_path):
    design = load_schematic(
        write(
            tmp_path / "t.kicad_sch",
            symbol("Device:R", "R1", 50, 53.81, extra=look),
            symbol("power:VCC", "#PWR1", 50, 50, value="+3V3", extra=look),
        )
    )
    assert design.part("R1").pins[0].net.name == "+3V3"


def test_stacked_pins_are_expanded(tmp_path):
    design = load_schematic(write(tmp_path / "t.kicad_sch", symbol("test:STACK", "J1", 50, 50)))
    assert [pin.number for pin in design.part("J1").pins] == ["1", "2", "3", "7"]
    assert len(design.nets) == 1


def test_functions_of_a_pin(tmp_path):
    chosen = '(pin "42" (alternate "USART1_TX"))'
    design = load_schematic(
        write(
            tmp_path / "t.kicad_sch",
            symbol("test:MCU", "U1", 50, 50),
            symbol("test:MCU", "U2", 80, 50, extra=chosen),
        )
    )
    pins = [design.part(ref).pins[0] for ref in ("U1", "U2")]
    assert [(pin.name, pin.kind) for pin in pins] == [
        ("PB6", "bidirectional"),
        ("USART1_TX", "output"),
    ]
    assert all(pin.functions == ("I2C1_SCL", "USART1_TX") for pin in pins)


def test_parts_that_are_not_fitted(tmp_path):
    items = [resistor("R1", 50, 50, extra="(dnp yes)"), resistor("R2", 80, 50, extra="(dnp no)")]
    design = load_schematic(write(tmp_path / "t.kicad_sch", *items))
    assert [part.fitted for part in design.parts] == [False, True]


def child_sheet(folder, uuid, *items, file="child.kicad_sch"):
    return write(folder / file, *items, sheet_path=f"/{uuid}")


def test_sheet_pins_connect_hierarchical_labels(tmp_path):
    one = uid()
    child_sheet(
        tmp_path,
        one,
        resistor("R2", 50, 50),
        label("OUT", 50, 50, "hierarchical_label"),
        resistor("R3", 80, 50),
        label("INSIDE", 80, 50),
    )
    root = write(
        tmp_path / "t.kicad_sch",
        sheet("amp", "child.kicad_sch", {"OUT": (100, 105)}, one),
        resistor("R1", 100, 105),
        resistor("R4", 60, 50),
        label("INSIDE", 60, 50),
    )
    assert connections(root) == {
        "/amp/OUT": "R1.1 R2.1",
        "/amp/INSIDE": "R3.1",
        "/INSIDE": "R4.1",
    }


def test_a_file_used_twice_gives_separate_nets(tmp_path):
    one, two = uid(), uid()
    paths = [f'(path "PATH/{u}" (reference "{r}") (unit 1))' for u, r in ((one, "R1"), (two, "R2"))]
    part = resistor("R1", 50, 50).replace(
        '(path "PATH" (reference "R1") (unit 1))', " ".join(paths)
    )
    write(tmp_path / "child.kicad_sch", part, label("X", 50, 50))
    root = write(
        tmp_path / "t.kicad_sch",
        sheet("left", "child.kicad_sch", {}, one),
        sheet("right", "child.kicad_sch", {}, two),
    )
    assert connections(root) == {"/left/X": "R1.1", "/right/X": "R2.1"}


def test_buses_pass_through_sheet_pins(tmp_path):
    one, two = uid(), uid()
    for uuid, file, ref, name in ((one, "a", "R1", "D[0..1]"), (two, "b", "R2", "Q[0..1]")):
        child_sheet(
            tmp_path,
            uuid,
            resistor(ref, 50, 50),
            label(name[0] + "1", 50, 50),
            label(name, 90, 90, "hierarchical_label"),
            file=f"{file}.kicad_sch",
        )
    root = write(
        tmp_path / "t.kicad_sch",
        sheet("a", "a.kicad_sch", {"D[0..1]": (100, 105)}, one),
        sheet("b", "b.kicad_sch", {"Q[0..1]": (140, 105)}, two),
        wire(100, 105, 140, 105, "bus"),
    )
    assert list(connections(root).values()) == ["R1.1 R2.1"]


def test_bus_aliases_from_the_project_file(tmp_path):
    one, two = uid(), uid()
    for uuid, file, ref in ((one, "a", "R1"), (two, "b", "R2")):
        child_sheet(
            tmp_path,
            uuid,
            resistor(ref, 50, 50),
            label("I2C.SDA", 50, 50),
            label("I2C{pins}", 90, 90, "hierarchical_label"),
            file=f"{file}.kicad_sch",
        )
    root = write(
        tmp_path / "t.kicad_sch",
        sheet("a", "a.kicad_sch", {"I2C{pins}": (100, 105)}, one),
        sheet("b", "b.kicad_sch", {"I2C{pins}": (140, 105)}, two),
        wire(100, 105, 140, 105, "bus"),
    )
    (tmp_path / "t.kicad_pro").write_text(
        json.dumps({"schematic": {"bus_aliases": {"pins": ["SDA", "SCL"]}}})
    )
    assert list(connections(root).values()) == ["R1.1 R2.1"]


def test_text_variables_in_labels(tmp_path):
    root = write(
        tmp_path / "t.kicad_sch",
        resistor("R1", 50, 50),
        label("${RAIL}", 50, 50),
        resistor("R2", 80, 50),
        label("VBAT", 80, 50),
    )
    (tmp_path / "t.kicad_pro").write_text(json.dumps({"text_variables": {"RAIL": "VBAT"}}))
    assert connections(root) == {"/VBAT": "R1.1 R2.1"}


def test_problems_are_reported_and_do_not_stop_the_reader(tmp_path):
    one = uid()
    root = write(
        tmp_path / "t.kicad_sch",
        sheet("gone", "missing.kicad_sch", {}, one),
        sheet("loop", "t.kicad_sch", {}, uid()),
        symbol("test:UNKNOWN", "U9", 50, 50),
        resistor("R1", 80, 50),
    )
    design = load_schematic(root)
    assert [part.ref for part in design.parts] == ["R1"]
    assert "missing.kicad_sch is missing" in design.problems[0]
    assert "contains itself" in design.problems[1]
    assert "test:UNKNOWN has no drawing" in design.problems[2]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("EESchema Schematic File Version 4", "KiCad 5"),
        ("(kicad_pcb (version 1))", "not a KiCad schematic"),
        ("(kicad_sch (version 1)", "cannot be read"),
    ],
)
def test_unusable_files_explain_why(text, message, tmp_path):
    file = tmp_path / "t.kicad_sch"
    file.write_text(text)
    with pytest.raises(SchematicError, match=message):
        load_schematic(file)


def test_missing_file(tmp_path):
    with pytest.raises(SchematicError, match="does not exist"):
        load_schematic(tmp_path / "nothing.kicad_sch")
