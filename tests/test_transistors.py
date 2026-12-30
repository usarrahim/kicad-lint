import pytest

from circuits import design
from kicad_lint.parts import find
from kicad_lint.transistors import roles, side, usual_order


@pytest.mark.parametrize(
    ("value", "footprint", "pins", "order"),
    [
        ("BC847", "SOT-23", "B= E= C=", "BEC"),
        ("BC847W", "SOT-323_SC-70", "B= E= C=", "BEC"),
        ("AO3400A", "SOT-23-3", "G= S= D=", "GSD"),
        ("SI2301", "TSOT-23_HandSoldering", "G= S= D=", "GSD"),
        ("IRLZ44N", "TO-220-3_Vertical", "G= D= S=", "GDS"),
        ("AOD4184A", "TO-252-2", "G= D= S=", "GDS"),
        ("TIP122", "TO-220-3_Horizontal_TabDown", "B= C= E=", "BCE"),
        ("BCP56", "SOT-223-3_TabPin2", "B= C= E=", "BCE"),
        ("2N3904", "TO-92_Inline", "E= B= C=", "EBC"),
        ("BC547C", "TO-92L_HandSolder", "C= B= E=", "CBE"),
        ("2SC945", "TO-92", "E= C= B=", "ECB"),
        ("2N7000", "TO-92", "S= G= D=", "SGD"),
        ("BS170", "TO-92", "D= G= S=", None),  # makers do not agree on the order
        ("2SC945", "TO-220-3_Vertical", "E= C= B=", None),  # is not made in this package
        ("AO3400A", "SOT-23-3-pinswapped", "G= S= D=", None),
        ("AO3400A", "SOT-23-6", "G= S= D=", None),
        ("MMBFJ201", "SOT-23", "D= S= G=", None),
        ("RD16HHF1", "TO-220-3_Vertical", "G= S= D=", None),
    ],
)
def test_usual_order(value: str, footprint: str, pins: str, order: str | None) -> None:
    found = usual_order(design(f"Q1 {value}@{footprint} {pins}").part("Q1"))
    assert (found and found[0]) == order


@pytest.mark.parametrize(
    ("pins", "found"),
    [
        ("G= S= D=", "GSD"),
        ("Gate= Drain= Source=", "GDS"),
        ("B= C= E= C=", "BCE"),
        ("S1= G1= D2= S2= G2= D1=", ""),
        ("G= S= G= D=", ""),
        ("K= A= G=", ""),
    ],
)
def test_roles(pins: str, found: str) -> None:
    assert "".join(roles(design(f"Q1 X {pins}").part("Q1"))) == found


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("AO3401A", "p"),
        ("AO3400A", "n"),
        ("MMBT3906", "p"),
        ("Transistor_FET:Q_PMOS_GSD!XY1", "p"),
        ("Transistor_BJT:Q_NPN_BEC!XY1", "n"),
        ("XY1", ""),
    ],
)
def test_side(name: str, expected: str) -> None:
    assert side(design(f"Q1 {name} G= S= D=").part("Q1")) == expected


def test_the_types_of_the_table() -> None:
    names = {"2N3904": "npn", "2N3906": "pnp", "BC557": "pnp", "TIP127": "pnp", "IRF9540": "pmos"}
    for name, type in names.items():
        found = find(name)
        assert found is not None
        assert found.type == type
