from circuits import design
from kicad_lint.finding import Problem, Severity
from kicad_lint.model import Place


def test_severity_order() -> None:
    assert sorted(Severity, key=lambda s: s.rank) == ["error", "warning", "info"]


def test_collects_parts_nets_and_the_place() -> None:
    made = design("U1 X VDD=+3V3 GND=GND\nR1 1k +3V3 GND")
    pin = made.part("U1").pins[0]
    pin.place = Place("/", "test.kicad_sch", 10, 20)
    found = Problem("wrong", (made.part("R1"), pin, made.net("GND"))).finding("r", Severity.ERROR)
    assert found.parts == ("R1", "U1")
    assert found.nets == ("+3V3", "GND")
    assert found.place == pin.place
    assert found.severity is Severity.ERROR


def test_a_problem_can_set_its_own_severity() -> None:
    made = design("R1 1k A B")
    problem = Problem("odd", (made.part("R1"),), severity=Severity.INFO)
    assert problem.finding("r", Severity.ERROR).severity is Severity.INFO


def test_fingerprint_depends_on_what_not_on_where_or_how() -> None:
    made = design("U1 X VDD=+3V3 GND=GND")
    one, two = made.part("U1").pins
    a = Problem("some text", (one, two)).finding("r", Severity.ERROR)
    b = Problem("other text", (two, one)).finding("r", Severity.INFO)
    c = Problem("some text", (one,)).finding("r", Severity.ERROR)
    assert a.fingerprint == b.fingerprint
    assert a.fingerprint != c.fingerprint
    assert len(a.fingerprint) == 16
