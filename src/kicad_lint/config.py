"""Settings from ``kicad-lint.toml``."""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from difflib import get_close_matches
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from .finding import Finding, Severity
from .rules import RULES

FILE_NAME = "kicad-lint.toml"
NEVER = "never"


class ConfigError(ValueError):
    """The settings cannot be used. The message is meant for the user."""


@dataclass(frozen=True, slots=True)
class Accepted:
    """A finding somebody has looked at and wants to keep as it is."""

    rule: str
    parts: tuple[str, ...] = ()
    nets: tuple[str, ...] = ()
    reason: str = ""

    def covers(self, finding: Finding) -> bool:
        return (
            self.rule == finding.rule
            and _matches(self.parts, finding.parts)
            and _matches(self.nets, finding.nets)
        )


def _matches(patterns: tuple[str, ...], names: tuple[str, ...]) -> bool:
    return not patterns or any(fnmatchcase(name, p) for name in names for p in patterns)


@dataclass(frozen=True, slots=True)
class Config:
    rules: tuple[str, ...] = tuple(RULES)
    severity: Mapping[str, Severity] = field(default_factory=dict)
    voltages: Mapping[str, float] = field(default_factory=dict)
    accepted: tuple[Accepted, ...] = ()
    show: Severity = Severity.WARNING
    """The lowest severity that is listed."""
    fail_on: Severity | None = Severity.ERROR
    """The lowest severity that counts as a failure. None: nothing does."""
    baseline: Path | None = None


def find_config(schematic: Path) -> Path | None:
    """The nearest settings file, from the folder of the schematic up to the repository."""
    for folder in schematic.resolve().parents:
        file = folder / FILE_NAME
        if file.is_file():
            return file
        if (folder / ".git").exists():
            return None
    return None


def load_config(file: Path) -> Config:
    try:
        raw = tomllib.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"{file}: {error}") from None
    try:
        return _config(raw, file.parent)
    except ConfigError as error:
        raise ConfigError(f"{file}: {error}") from None


_KEYS = ("select", "ignore", "severity", "voltages", "accept", "show", "fail-on", "baseline")


def _config(raw: dict[str, Any], folder: Path) -> Config:
    for key in raw:
        if key not in _KEYS:
            raise ConfigError(f"unknown setting {key!r}{_hint(key, _KEYS)}")
    baseline = raw.get("baseline")
    if baseline is not None and not isinstance(baseline, str):
        raise ConfigError("baseline must be a file name")
    severity = _table(raw, "severity")
    check_rules(severity)
    return Config(
        rules=choose_rules(_names(raw, "select"), _names(raw, "ignore")),
        severity={rule: parse_severity(text, rule) for rule, text in severity.items()},
        voltages=dict(_voltages(_table(raw, "voltages"))),
        accepted=tuple(_accepted(raw.get("accept", []))),
        show=parse_severity(raw.get("show", Severity.WARNING), "show"),
        fail_on=parse_fail_on(raw.get("fail-on", Severity.ERROR)),
        baseline=folder / baseline if baseline else None,
    )


def check_rules(names: Iterable[str]) -> None:
    for name in names:
        if name not in RULES:
            raise ConfigError(f"there is no rule {name!r}{_hint(name, RULES)}")


def choose_rules(select: Iterable[str], ignore: Iterable[str]) -> tuple[str, ...]:
    """The selected rules, or all of them, without the ignored ones."""
    select, ignore = list(select), list(ignore)
    check_rules([*select, *ignore])
    return tuple(name for name in RULES if (not select or name in select) and name not in ignore)


def parse_severity(text: object, what: str) -> Severity:
    try:
        return Severity(str(text))
    except ValueError:
        raise ConfigError(f"{what} must be error, warning or info, not {text!r}") from None


def parse_fail_on(text: object) -> Severity | None:
    if text == NEVER:
        return None
    try:
        return parse_severity(text, "fail-on")
    except ConfigError:
        raise ConfigError(f"fail-on must be error, warning, info or never, not {text!r}") from None


def _hint(word: str, known: Iterable[str]) -> str:
    close = get_close_matches(word, list(known), n=1)
    return f". Did you mean {close[0]!r}?" if close else ""


def _table(raw: dict[str, Any], key: str) -> dict[str, Any]:
    found = raw.get(key, {})
    if not isinstance(found, dict):
        raise ConfigError(f"{key} must be a table: [{key}]")
    return found


def _names(raw: dict[str, Any], key: str) -> tuple[str, ...]:
    found = raw.get(key, [])
    if isinstance(found, str):
        return (found,)
    if not isinstance(found, list) or not all(isinstance(name, str) for name in found):
        raise ConfigError(f"{key} must be a list of names")
    return tuple(found)


def _voltages(table: dict[str, Any]) -> Iterator[tuple[str, float]]:
    for net, volts in table.items():
        if isinstance(volts, bool) or not isinstance(volts, int | float):
            raise ConfigError(f"the voltage of {net} must be a number, for example 3.3")
        yield net, float(volts)


def _accepted(entries: object) -> Iterator[Accepted]:
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ConfigError("accept must be written as [[accept]]")
    for entry in entries:
        for key in entry:
            if key not in ("rule", "parts", "nets", "reason"):
                raise ConfigError(f"unknown key {key!r} in [[accept]]")
        rule = entry.get("rule")
        if not isinstance(rule, str):
            raise ConfigError("every [[accept]] needs a rule")
        check_rules([rule])
        yield Accepted(
            rule, _names(entry, "parts"), _names(entry, "nets"), str(entry.get("reason", ""))
        )
