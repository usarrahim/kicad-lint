"""What a rule reports."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum

from .model import Net, Part, Pin, Place


class Severity(StrEnum):
    ERROR = "error"
    """The circuit will not work as drawn, or a part may be damaged."""
    WARNING = "warning"
    """Often a mistake. There can be a good reason for it, so look at it."""
    INFO = "info"
    """Unusual or incomplete, but it can be fine."""

    @property
    def rank(self) -> int:
        """0 for errors, 2 for infos."""
        return (Severity.ERROR, Severity.WARNING, Severity.INFO).index(self)


@dataclass(frozen=True, slots=True)
class Finding:
    """One possible mistake."""

    rule: str
    severity: Severity
    message: str
    fix: str = ""
    parts: tuple[str, ...] = ()
    nets: tuple[str, ...] = ()
    places: tuple[Place, ...] = ()
    """Where the parts and pins are drawn, the main thing first."""
    evidence: str = ""
    """Where the limit comes from, for example a datasheet with its page."""

    @property
    def place(self) -> Place | None:
        return self.places[0] if self.places else None

    @property
    def fingerprint(self) -> str:
        """Stays the same when the drawing is rearranged. Used by the baseline."""
        text = "|".join((self.rule, *sorted(self.parts), "", *sorted(self.nets)))
        return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class Problem:
    """A finding as a rule states it. ``at`` lists what it is about, the main thing first."""

    message: str
    at: tuple[Pin | Part | Net, ...]
    fix: str = ""
    severity: Severity | None = None
    evidence: str = ""

    def finding(self, rule: str, severity: Severity) -> Finding:
        parts: dict[str, None] = {}
        nets: dict[str, None] = {}
        places: dict[Place, None] = {}
        on_nets: list[Place] = []
        for item in self.at:
            if isinstance(item, Net):
                nets[item.title] = None
                spot = None
                on_nets += [pin.place for pin in item.pins if pin.place]
            elif isinstance(item, Pin):
                parts[item.part.ref] = None
                nets[item.net.title] = None
                spot = item.place or item.part.place
            else:
                parts[item.ref] = None
                spot = item.place
            if spot:
                places[spot] = None
        return Finding(
            rule,
            self.severity or severity,
            self.message,
            self.fix,
            tuple(parts),
            tuple(nets),
            tuple(places) or tuple(on_nets[:1]),
            self.evidence,
        )
