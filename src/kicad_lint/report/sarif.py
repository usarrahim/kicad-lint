"""SARIF 2.1.0, which GitHub shows under Security > Code scanning."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

from .. import __version__
from ..check import Result
from ..finding import Finding, Severity
from ..rules import RULES, Rule
from . import REPOSITORY, line_of, rule_url, sheet_file

_LEVELS = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.INFO: "note"}


def write_sarif(results: Sequence[Result]) -> str:
    run = {
        "tool": {
            "driver": {
                "name": "kicad-lint",
                "version": __version__,
                "informationUri": REPOSITORY,
                "rules": [_rule(rule) for rule in RULES.values()],
            }
        },
        "columnKind": "unicodeCodePoints",
        "results": [_result(f, result) for result in results for f in result.findings],
    }
    log = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [run],
    }
    return json.dumps(log, indent=2, ensure_ascii=False) + "\n"


def _rule(rule: Rule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "shortDescription": {"text": rule.title},
        "fullDescription": {"text": rule.text.partition("\n\n")[0].replace("\n", " ")},
        "help": {"text": rule.text, "markdown": rule.text},
        "helpUri": rule_url(rule.id),
        "defaultConfiguration": {"level": _LEVELS[rule.severity]},
    }


def _result(finding: Finding, result: Result) -> dict[str, Any]:
    text = " ".join(filter(None, [finding.message, finding.fix]))
    if finding.evidence:
        text += f" ({finding.evidence})"
    place = finding.place
    file = sheet_file(result, place) if place else result.name
    line = line_of(result, place) if place else 1
    names = [*finding.parts, *finding.nets]
    return {
        "ruleId": finding.rule,
        "ruleIndex": list(RULES).index(finding.rule),
        "level": _LEVELS[finding.severity],
        "message": {"text": text},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": quote(file)},
                    "region": {"startLine": line},
                },
                "logicalLocations": [{"name": name} for name in names],
            }
        ],
        "partialFingerprints": {"kicadLint/v1": finding.fingerprint},
    }
