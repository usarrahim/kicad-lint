"""JSON for other programs."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from .. import __version__
from ..check import Result
from ..finding import Finding, Severity
from . import sheet_file, totals


def write_json(results: Sequence[Result]) -> str:
    counts = totals(results)
    report = {
        "tool": "kicad-lint",
        "version": __version__,
        "summary": {severity.value: counts[severity] for severity in Severity},
        "schematics": [_schematic(result) for result in results],
    }
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def _schematic(result: Result) -> dict[str, Any]:
    design = result.design
    return {
        "file": result.name,
        "parts": len(design.parts),
        "nets": len(design.nets),
        "sheets": len(design.sheets),
        "problems": design.problems,
        "not_listed": sum(result.below.values()),
        "accepted": result.accepted,
        "in_baseline": result.known,
        "findings": [_finding(finding, result) for finding in result.findings],
    }


def _finding(finding: Finding, result: Result) -> dict[str, Any]:
    place = finding.place
    return {
        "rule": finding.rule,
        "severity": finding.severity.value,
        "message": finding.message,
        "fix": finding.fix,
        "source": finding.evidence,
        "parts": list(finding.parts),
        "nets": list(finding.nets),
        "place": place
        and {
            "file": sheet_file(result, place),
            "sheet": place.sheet,
            "x": round(place.x, 2),
            "y": round(place.y, 2),
        },
        "fingerprint": finding.fingerprint,
    }
