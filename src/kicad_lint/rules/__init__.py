"""The checks. Each rule is a function that looks at a circuit and yields problems."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from importlib import import_module

from ..circuit import Circuit
from ..finding import Finding, Problem, Severity

ERROR, WARNING, INFO = Severity.ERROR, Severity.WARNING, Severity.INFO

Check = Callable[[Circuit], Iterable[Problem]]


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    title: str
    severity: Severity
    check: Check

    @property
    def text(self) -> str:
        """The explanation, in Markdown."""
        return inspect.getdoc(self.check) or ""

    def run(self, circuit: Circuit) -> Iterator[Finding]:
        for problem in self.check(circuit):
            yield problem.finding(self.id, self.severity)


RULES: dict[str, Rule] = {}


def listed(names: Sequence[str], most: int = 4) -> str:
    """``U1``, ``U1 and U2`` or ``U1, U2, U3 and 5 others``."""
    words = list(names)
    if len(words) > most:
        words = [*words[: most - 1], f"{len(words) - most + 1} others"]
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def rule(id: str, title: str, severity: Severity) -> Callable[[Check], Check]:
    """Register a check under a short name."""

    def register(check: Check) -> Check:
        if id in RULES:
            raise ValueError(f"two rules are called {id}")
        RULES[id] = Rule(id, title, severity, check)
        return check

    return register


for _module in (
    "supplies",
    "signals",
    "discretes",
    "transistors",
    "converters",
    "limits",
    "chips",
    "stm32",
    "others",
):
    import_module(f"{__name__}.{_module}")
