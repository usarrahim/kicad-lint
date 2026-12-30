"""Finds the schematics that a path stands for."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

from .read.sch_file import SchematicError

_SUB_SHEET = re.compile(r'\(property\s+"Sheet ?file"\s+"((?:[^"\\]|\\.)*)"')
_SKIPPED_FOLDERS = {"node_modules", "__pycache__", "venv", "site-packages"}


def find_schematics(path: Path) -> list[Path]:
    """The root schematics behind a schematic, a project file or a folder.

    In a folder every project counts. A schematic without a project counts if no other schematic
    uses it as a sheet.
    """
    if path.is_file():
        schematic = path.with_suffix(".kicad_sch") if path.suffix == ".kicad_pro" else path
        if schematic.suffix != ".kicad_sch":
            raise SchematicError(f"{path} is not a KiCad schematic (.kicad_sch)")
        if not schematic.is_file():
            raise SchematicError(f"{schematic} does not exist")
        return [schematic]
    if not path.is_dir():
        raise SchematicError(f"{path} does not exist")

    roots: list[Path] = []
    loose: list[Path] = []
    projects: set[Path] = set()
    for folder, names in _folders(path):
        sheets = sorted(name for name in names if _is_schematic(name))
        if any(name.endswith(".kicad_pro") for name in names):
            projects.add(folder)
        for name in sheets:
            has_project = f"{name.removesuffix('.kicad_sch')}.kicad_pro" in names
            (roots if has_project else loose).append(folder / name)
    # Sheets next to a project that does not use them are left over.
    loose = [file for file in loose if not projects.intersection(file.parents)]
    used = {sheet for file in loose for sheet in _sheets_of(file)}
    found = sorted([*roots, *(file for file in loose if file.resolve() not in used)])
    if not found:
        raise SchematicError(f"there is no KiCad schematic (.kicad_sch) in {path}")
    return found


def _folders(top: Path) -> Iterator[tuple[Path, set[str]]]:
    for folder, below, names in os.walk(top):
        below[:] = [n for n in below if not n.startswith(".") and n not in _SKIPPED_FOLDERS]
        yield Path(folder), set(names)


def _is_schematic(name: str) -> bool:
    return name.endswith(".kicad_sch") and not name.startswith(("_autosave-", "~", "."))


def _sheets_of(file: Path) -> Iterator[Path]:
    text = file.read_text(encoding="utf-8", errors="replace")
    for name in _SUB_SHEET.findall(text):
        yield (file.parent / name.replace("\\", "/")).resolve()
