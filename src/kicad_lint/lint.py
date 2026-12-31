"""Runs the rules on a circuit and puts the findings in order."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import replace

from .circuit import Circuit
from .finding import Finding
from .rules import RULES

# Rules that say the same as "missing-decoupling" if they have found something on the same net.
_NO_CAPACITOR = ("no-supply", "regulator-capacitors")


def lint(circuit: Circuit, rules: Iterable[str] = RULES) -> list[Finding]:
    """The findings of these rules, the most serious ones first."""
    found = [finding for name in rules for finding in RULES[name].run(circuit)]
    found = [finding for finding in found if not _is_covered(finding, found)]
    order = {name: number for number, name in enumerate(RULES)}
    return sorted(_joined(found), key=lambda f: (f.severity.rank, order[f.rule]))


def _is_covered(finding: Finding, others: list[Finding]) -> bool:
    """Whether another finding says the same or explains this one."""
    if finding.rule == "missing-decoupling":
        known = {net for other in others if other.rule in _NO_CAPACITOR for net in other.nets}
        if set(finding.nets) <= known:
            return True
    for other in others:
        if other.rule == finding.rule or not set(other.nets) & set(finding.nets):
            continue
        if other.rule == "shorted-rails":
            return True  # everything on such a net looks wrong
        if finding.rule == "unusual-pin" and (
            other.rule == "crystal-capacitors" or set(other.parts) & set(finding.parts)
        ):
            return True
    return False


def _joined(findings: list[Finding]) -> Iterator[Finding]:
    """One finding for all copies of a sheet that is used more than once."""
    groups: dict[object, list[Finding]] = {}
    for finding in {(finding.rule, finding.message): finding for finding in findings}.values():
        place = finding.place
        key = (finding.rule, place.file, place.x, place.y) if place else id(finding)
        groups.setdefault(key, []).append(finding)
    for group in groups.values():
        sheets = {finding.place.sheet for finding in group if finding.place}
        if len(sheets) != len(group) or len(group) == 1:
            yield from group
            continue
        first = group[0]
        yield replace(
            first,
            message=f"{first.message} The same in {_copies(len(group) - 1)} of this sheet.",
            parts=tuple(dict.fromkeys(part for finding in group for part in finding.parts)),
            nets=tuple(dict.fromkeys(net for finding in group for net in finding.nets)),
        )


def _copies(count: int) -> str:
    return "the other copy" if count == 1 else f"the {count} other copies"
