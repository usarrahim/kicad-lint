"""Annotations for GitHub Actions and Markdown for its job summary."""

from __future__ import annotations

from collections.abc import Sequence

from ..check import Result
from ..finding import Finding, Severity
from . import WORDS, line_of, remarks, rule_url, sheet_file, summary

_COMMANDS = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.INFO: "notice"}


def write_github(results: Sequence[Result]) -> str:
    """Workflow commands. GitHub turns them into annotations on the pull request."""
    lines = [_command(finding, result) for result in results for finding in result.findings]
    return "\n".join([*lines, summary(results), *remarks(results)]) + "\n"


def _command(finding: Finding, result: Result) -> str:
    place = finding.place
    file = sheet_file(result, place) if place else result.name
    line = line_of(result, place) if place else 1
    text = "\n".join(filter(None, [finding.message, finding.fix]))
    where = f"file={_property(file)},line={line},title={_property(finding.rule)}"
    return f"::{_COMMANDS[finding.severity]} {where}::{_message(text)}"


def _message(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _property(text: str) -> str:
    return _message(text).replace(":", "%3A").replace(",", "%2C")


def write_markdown(results: Sequence[Result]) -> str:
    """Tables for a job summary or a comment on a pull request."""
    lines = ["## kicad-lint", "", f"**{summary(results)}**", ""]
    for result in results:
        lines += [f"- Could not read everything: {_cell(text)}" for text in result.design.problems]
        if not result.findings:
            continue
        lines += [f"### {_cell(result.name)}", "", "| | Finding | Rule |", "|---|---|---|"]
        for finding in result.findings:
            text = "<br>".join(_cell(t) for t in (finding.message, finding.fix) if t)
            if finding.evidence:
                text += f"<br><sub>{_cell(finding.evidence)}</sub>"
            rule = f"[{finding.rule}]({rule_url(finding.rule)})"
            lines.append(f"| {WORDS[finding.severity]} | {text} | {rule} |")
        lines.append("")
    return "\n".join([*lines, *remarks(results)]).rstrip() + "\n"


def _cell(text: str) -> str:
    for char in "\\`*_[]<>|#~":
        text = text.replace(char, f"\\{char}")
    return text.replace("\n", " ")
