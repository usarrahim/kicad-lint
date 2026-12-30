"""Writes the findings in different formats."""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Sequence

from ..check import Result
from ..finding import Severity
from ..model import Place

REPOSITORY = "https://github.com/usarrahim/kicad-lint"
WORDS = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.INFO: "note"}


def rule_url(rule: str) -> str:
    return f"{REPOSITORY}/blob/main/docs/rules.md#{rule}"


def plural(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"


def joined(words: list[str]) -> str:
    """``a``, ``a and b`` or ``a, b and c``."""
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def counted(numbers: Counter[Severity]) -> str:
    """``2 errors and 1 warning``. Empty if there are none."""
    words = [plural(numbers[s], WORDS[s]) for s in Severity if numbers[s]]
    return joined(words) if words else ""


def totals(results: Sequence[Result]) -> Counter[Severity]:
    return Counter(finding.severity for result in results for finding in result.findings)


def summary(results: Sequence[Result]) -> str:
    """``2 errors and 1 warning in 3 schematics.``"""
    where = f" in {len(results)} schematics" if len(results) > 1 else ""
    return f"{counted(totals(results)) or 'No problems found'}{where}."


def remarks(results: Sequence[Result]) -> list[str]:
    """What the report leaves out."""
    lines = []
    below = sum((result.below for result in results), Counter[Severity]())
    if below:
        lowest = max(below, key=lambda severity: severity.rank)
        lines.append(f"Not listed: {counted(below)}. Add --show {lowest} to see them.")
    if accepted := sum(result.accepted for result in results):
        lines.append(f"Accepted in the settings or in the schematic: {accepted}.")
    if known := sum(result.known for result in results):
        lines.append(f"Already in the baseline: {known}.")
    return lines


def sheet_file(result: Result, place: Place) -> str:
    """The sheet file, seen from where the schematic is seen."""
    folder = posixpath.dirname(result.name)
    return posixpath.normpath(posixpath.join(folder, place.file))


def line_of(result: Result, place: Place) -> int:
    """The line of the file where the symbol starts."""
    text = result.sheet_text(place.file)
    found = re.search(rf'\(uuid "?{re.escape(place.uuid)}"?\)', text) if place.uuid else None
    if not found:
        return 1
    start = max(text.rfind(f"\n{indent}(symbol", 0, found.start()) for indent in ("", "\t", "  "))
    return text.count("\n", 0, max(start, 0) + 1) + 1
