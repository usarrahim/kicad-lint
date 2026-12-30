"""Findings that were there before, so that only new ones are reported."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path

from .config import ConfigError
from .finding import Finding

_VERSION = 1

Known = dict[str, Counter[str]]
"""How often each fingerprint is known, for every schematic."""


def read_baseline(file: Path) -> Known:
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
        if raw["version"] != _VERSION:
            raise ConfigError(f"{file} was written by another version of kicad-lint")
        return {
            str(schematic): Counter(str(entry["fingerprint"]) for entry in entries)
            for schematic, entries in raw["schematics"].items()
        }
    except OSError as error:
        raise ConfigError(f"{file}: {error.strerror}") from None
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        if isinstance(error, ConfigError):
            raise
        raise ConfigError(f"{file} is not a baseline of kicad-lint") from None


def write_baseline(file: Path, found: Mapping[str, Iterable[Finding]]) -> int:
    """Write the findings of all schematics. Returns how many there are."""
    schematics = {
        schematic: [
            {"fingerprint": f.fingerprint, "rule": f.rule, "message": f.message}
            for f in sorted(findings, key=lambda f: (f.rule, f.message))
        ]
        for schematic, findings in sorted(found.items())
    }
    text = json.dumps({"version": _VERSION, "schematics": schematics}, indent=2, ensure_ascii=False)
    file.write_text(text + "\n", encoding="utf-8", newline="\n")
    return sum(map(len, schematics.values()))


def without_known(findings: Iterable[Finding], known: Counter[str]) -> list[Finding]:
    """The findings that the baseline does not list."""
    left = Counter(known)
    fresh = []
    for finding in findings:
        if left[finding.fingerprint] > 0:
            left[finding.fingerprint] -= 1
        else:
            fresh.append(finding)
    return fresh
