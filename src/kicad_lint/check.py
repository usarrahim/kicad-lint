"""Checks schematic files: reads them, runs the rules and drops what the user does not want."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from .baseline import without_known
from .circuit import Circuit
from .config import Config
from .finding import Finding, Severity
from .lint import lint
from .model import Design
from .read.netlister import load_schematic

IGNORE_FIELD = "kicad-lint"
"""Symbol field that switches rules off for one part."""


@dataclass(slots=True)
class Result:
    """What is known about one schematic after the check."""

    file: Path
    name: str
    """The file as the reports name it."""
    design: Design
    findings: list[Finding] = field(default_factory=list)
    """The findings to list, the most serious ones first."""
    below: Counter[Severity] = field(default_factory=Counter)
    """Findings below the severity that is shown."""
    accepted: int = 0
    known: int = 0
    """Findings that the baseline already has."""
    _texts: dict[str, str] = field(default_factory=dict, repr=False)

    def sheet_text(self, name: str) -> str:
        """The contents of a sheet file, named as in ``Place.file``."""
        if name not in self._texts:
            try:
                text = (self.file.parent / name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            self._texts[name] = text
        return self._texts[name]


def check(design: Design, config: Config) -> tuple[list[Finding], int]:
    """The findings in a design and the number of findings that were accepted."""
    circuit = Circuit(design, dict(config.voltages))
    ignored = _ignored_by_field(design)
    kept, accepted = [], 0
    for finding in lint(circuit, config.rules):
        if any(entry.covers(finding) for entry in config.accepted) or any(
            {finding.rule, "all"} & ignored.get(ref, set()) for ref in finding.parts
        ):
            accepted += 1
            continue
        severity = config.severity.get(finding.rule)
        kept.append(replace(finding, severity=severity) if severity else finding)
    return sorted(kept, key=lambda finding: finding.severity.rank), accepted


def check_file(file: Path, name: str, config: Config, known: Counter[str] | None = None) -> Result:
    result = Result(file, name, load_schematic(file))
    findings, result.accepted = check(result.design, config)
    if known:
        fresh = without_known(findings, known)
        result.known, findings = len(findings) - len(fresh), fresh
    result.findings = [f for f in findings if f.severity.rank <= config.show.rank]
    result.below = Counter(f.severity for f in findings if f.severity.rank > config.show.rank)
    return result


def _ignored_by_field(design: Design) -> dict[str, set[str]]:
    """Rules that are switched off with a field of a symbol, such as ``ignore led-resistor``."""
    found: dict[str, set[str]] = {}
    for part in design.parts:
        for name, text in part.fields.items():
            if name.strip().lower() == IGNORE_FIELD:
                words = set(re.findall(r"[\w-]+", text.lower())) - {"ignore"}
                found.setdefault(part.ref, set()).update(words or {"all"})
    return found


def worst(results: Iterable[Result]) -> Severity | None:
    """The highest severity in all results, listed or not."""
    present = {f.severity for r in results for f in r.findings}
    present.update(severity for r in results for severity in r.below)
    return min(present, key=lambda severity: severity.rank, default=None)
