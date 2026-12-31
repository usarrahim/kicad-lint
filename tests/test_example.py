"""The example has to show what its documentation says."""

from __future__ import annotations

from pathlib import Path

from kicad_lint.circuit import Circuit
from kicad_lint.lint import lint
from kicad_lint.read.netlister import load_schematic

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_plant_watering_has_seven_mistakes() -> None:
    design = load_schematic(EXAMPLES / "plant-watering" / "plant-watering.kicad_sch")
    assert [finding.rule for finding in lint(Circuit(design))] == [
        "no-supply",
        "swapped-label",
        "reversed-polarity",
        "usb-c-cc",
        "esp32-enable",
        "flyback-diode",
        "gate-drive",
    ]
