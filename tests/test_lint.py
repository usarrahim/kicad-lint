from circuits import circuit, design
from kicad_lint.circuit import Circuit
from kicad_lint.lint import lint
from kicad_lint.model import Place

SUPPLY = """
J1 Conn_01x02 1=+5V 2=GND
U1 AMS1117-3.3 GND=GND VO=+3V3 VI=+5V
C1 10uF +5V GND
C2 22uF +3V3 GND
"""
LED = "J1 Conn_01x02 1=+5V 2=GND\nLED1 red +5V GND\nLED2 red +5V GND"


def test_errors_come_first() -> None:
    found = lint(circuit(LED + "\nU1 STM32G030F6 VDD=+3V3 VSS=GND"))
    ranks = [finding.severity.rank for finding in found]
    assert len(set(ranks)) > 1
    assert ranks == sorted(ranks)


def test_runs_only_the_chosen_rules() -> None:
    text = LED + "\nU1 STM32G030F6 VDD=+3V3 VSS=GND"
    assert {finding.rule for finding in lint(circuit(text), ["led-resistor"])} == {"led-resistor"}


def test_a_rail_without_a_source_needs_no_capacitor() -> None:
    found = lint(circuit(SUPPLY + "U2 STM32G030F6 VDD=+3.3V VSS=GND PA0=A\nR3 1k A GND"))
    assert [finding.rule for finding in found] == ["no-supply"]


def test_copies_of_a_sheet_give_one_finding() -> None:
    made = design(LED)
    for number, name in enumerate(("LED1", "LED2"), 1):
        made.part(name).place = Place(f"/channel{number}", "channel.kicad_sch", 10, 20)
    found = lint(Circuit(made))
    assert len(found) == 1
    assert found[0].message.endswith("The same in the other copy of this sheet.")
    assert found[0].parts == ("LED1", "LED2")


def test_two_findings_at_one_place_stay_apart() -> None:
    made = design(LED)
    for name in ("LED1", "LED2"):
        made.part(name).place = Place("/", "main.kicad_sch", 10, 20)
    assert len(lint(Circuit(made))) == 2
