"""Plain text for the terminal."""

from __future__ import annotations

import textwrap
from collections.abc import Iterator, Sequence

from ..check import Result
from ..finding import Finding, Severity
from . import WORDS, plural, remarks, summary

_COLORS = {Severity.ERROR: "31;1", Severity.WARNING: "33;1", Severity.INFO: "36;1"}
_DIM = "2"


def write_text(results: Sequence[Result], color: bool = False, width: int = 100) -> str:
    lines: list[str] = []
    for result in results:
        if result.findings or result.design.problems or len(results) == 1:
            size = f"{plural(len(result.design.parts), 'part')}, {_sheets(result)}"
            lines += [f"{_paint(result.name, '1', color)}  ({size})", ""]
        for problem in result.design.problems:
            lines += [f"  Could not read everything: {problem}", ""]
        for finding in result.findings:
            lines += [*_lines(finding, color, width), ""]
    lines += [summary(results), *(_paint(text, _DIM, color) for text in remarks(results))]
    if rules := {finding.rule: None for result in results for finding in result.findings}:
        hint = f"To read more about a rule: kicad-lint --explain {next(iter(rules))}"
        lines.append(_paint(hint, _DIM, color))
    return "\n".join(lines) + "\n"


def _lines(finding: Finding, color: bool, width: int) -> Iterator[str]:
    word = WORDS[finding.severity]
    indent = " " * (len(word) + 4)
    text = f"{finding.message} [{finding.rule}]"
    body = _wrap(text, width - len(indent)) or [""]
    yield f"  {_paint(word, _COLORS[finding.severity], color)}: {body[0]}"
    yield from (indent + line for line in body[1:])
    notes = [("Fix", finding.fix), ("Source", finding.evidence), ("Where", _where(finding))]
    for title, note in notes:
        if note:
            lines = _wrap(f"{title}: {note}", width - len(indent) - 2)
            yield from (
                indent + ("  " if number else "") + line for number, line in enumerate(lines)
            )


def _wrap(text: str, width: int) -> list[str]:
    return textwrap.wrap(text, width, break_long_words=False, break_on_hyphens=False)


def _where(finding: Finding) -> str:
    place = finding.place
    if place is None:
        return ""
    sheet = "" if place.sheet == "/" else f"sheet {place.sheet.strip('/')}, "
    return f"{sheet}x {place.x:.0f} mm, y {place.y:.0f} mm"


def _sheets(result: Result) -> str:
    return plural(len(result.design.sheets), "sheet")


def _paint(text: str, code: str, color: bool) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if color else text
