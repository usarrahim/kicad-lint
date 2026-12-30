from pathlib import Path

import pytest

import drawing
from kicad_lint.project import find_schematics
from kicad_lint.read.sch_file import SchematicError


def test_a_project_stands_for_its_schematic(board: Path) -> None:
    schematic = board / "board.kicad_sch"
    assert find_schematics(schematic) == [schematic]
    assert find_schematics(board / "board.kicad_pro") == [schematic]


def test_a_folder_gives_projects_and_not_their_sheets(board: Path) -> None:
    assert find_schematics(board.parent) == [board / "board.kicad_sch"]


def test_schematics_without_a_project(tmp_path: Path) -> None:
    main = drawing.write(
        tmp_path / "main.kicad_sch", drawing.sheet("A", "sub/a.kicad_sch", {}, drawing.uid())
    )
    (tmp_path / "sub").mkdir()
    drawing.write(tmp_path / "sub" / "a.kicad_sch")
    other = drawing.write(tmp_path / "sub" / "other.kicad_sch")
    drawing.write(tmp_path / "_autosave-main.kicad_sch")
    assert find_schematics(tmp_path) == [main, other]


@pytest.mark.parametrize("name", ["nowhere", "empty", "notes.txt", "alone.kicad_pro"])
def test_says_what_is_wrong(tmp_path: Path, name: str) -> None:
    (tmp_path / "empty").mkdir()
    (tmp_path / "notes.txt").write_text("hello")
    (tmp_path / "alone.kicad_pro").write_text("{}")
    with pytest.raises(SchematicError, match=r"exist|not a KiCad schematic|no KiCad schematic"):
        find_schematics(tmp_path / name)
