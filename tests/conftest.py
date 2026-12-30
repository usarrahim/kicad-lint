from __future__ import annotations

from pathlib import Path

import pytest

import drawing


@pytest.fixture
def board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder of a small project with two mistakes. It is the current folder.

    R1 has both ends on SDA. On the sheet "Lights", the same is true for R9.
    """
    folder = tmp_path / "hardware"
    folder.mkdir()
    (folder / "board.kicad_pro").write_text("{}", encoding="utf-8")
    drawing.write(
        folder / "board.kicad_sch",
        drawing.resistor("R1", 50, 50, value="1k"),
        drawing.wire(50, 50, 40, 50),
        drawing.wire(40, 50, 40, 57.62),
        drawing.wire(40, 57.62, 50, 57.62),
        drawing.label("SDA", 40, 50),
        drawing.sheet("Lights", "lights.kicad_sch", {}, LIGHTS),
    )
    drawing.write(
        folder / "lights.kicad_sch",
        drawing.resistor("R9", 80, 80, value="1k"),
        drawing.wire(80, 80, 70, 80),
        drawing.wire(70, 80, 70, 87.62),
        drawing.wire(70, 87.62, 80, 87.62),
        sheet_path=f"/{LIGHTS}",
    )
    monkeypatch.chdir(tmp_path)
    return folder


LIGHTS = "00000000-0000-0000-0000-00000000aaaa"
