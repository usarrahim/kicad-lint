import pytest

from kicad_lint.read.bus import parse_bus


def nets(text, aliases=None):
    bus = parse_bus(text, aliases or {})
    return None if bus is None else [net for _, net in bus.members]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("D[0..3]", ["D0", "D1", "D2", "D3"]),
        ("D[3..0]", ["D0", "D1", "D2", "D3"]),
        ("~{BE[0..1]}", ["~{BE0}", "~{BE1}"]),
        ("LVDS[0..1]_P", ["LVDS0_P", "LVDS1_P"]),
        ("{SDA SCL}", ["SDA", "SCL"]),
        ("I2C{SDA, SCL}", ["I2C.SDA", "I2C.SCL"]),
        ("MEM{A[0..1] ~{WE}}", ["MEM.A0", "MEM.A1", "MEM.~{WE}"]),
    ],
)
def test_bus_labels(text, expected):
    assert nets(text) == expected


@pytest.mark.parametrize("text", ["SDA", "~{RESET}", "V_{IN}", "OUT[3]", "A[x..y]", "", "}"])
def test_ordinary_names_are_not_buses(text):
    assert nets(text) is None


def test_aliases_are_expanded_once():
    assert nets("USB{pair}", {"pair": ["D+", "D-"]}) == ["USB.D+", "USB.D-"]
    assert nets("{loop}", {"loop": ["loop", "A"]}) == ["loop", "A"]


def test_vectors_match_by_position_and_groups_by_name():
    assert parse_bus("D[0..1]", {}).vector
    assert not parse_bus("{A B}", {}).vector
