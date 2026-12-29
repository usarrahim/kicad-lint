"""Bus names: ``D[0..7]``, ``{SDA SCL}`` and ``MEM{A[0..3] CLK}``."""

from __future__ import annotations

import re
from dataclasses import dataclass

_VECTOR = re.compile(r"^([^\[\]\s]*)\[(\d+)\.\.(\d+)\]([^\[\]\s]*)$")
_MAX_WIDTH = 4096


@dataclass(frozen=True, slots=True)
class Bus:
    """The members of a bus label."""

    vector: bool
    """Vector members are matched by position, group members by name."""
    members: tuple[tuple[str, str], ...]
    """(name inside the bus, net name on the sheet)"""


def parse_bus(text: str, aliases: dict[str, list[str]]) -> Bus | None:
    """Return the bus described by a label, or None if it is an ordinary net name."""
    if not text or (text[-1] not in "]}" and "[" not in text):
        return None
    group = _group(text)
    if group is None:
        vector = _vector(text)
        return None if vector is None else Bus(True, tuple((name, name) for name in vector))
    prefix, pending = group
    members: list[tuple[str, str]] = []
    expanded: set[str] = set()
    while pending:
        name = pending.pop(0)
        if name in aliases and name not in expanded:
            expanded.add(name)
            pending = [*aliases[name], *pending]
            continue
        for member in _vector(name) or [name]:
            members.append((member, f"{prefix}.{member}" if prefix else member))
    return Bus(False, tuple(members))


def _vector(text: str) -> list[str] | None:
    match = _VECTOR.match(text)
    if not match:
        return None
    # KiCad numbers the members upwards, whatever order the label uses.
    low, high = sorted((int(match[2]), int(match[3])))
    if high - low > _MAX_WIDTH:
        return None
    return [f"{match[1]}{i}{match[4]}" for i in range(low, high + 1)]


def _group(text: str) -> tuple[str, list[str]] | None:
    """Split ``NAME{A B}``. The braces of ``~{RESET}`` are an overbar, not a group."""
    if not text.endswith("}"):
        return None
    start = -1
    for i, char in enumerate(text):
        if char == "{" and (i == 0 or text[i - 1] not in "~^_"):
            start = i
            break
    if start < 0:
        return None
    names, depth, current = [], 0, ""
    for char in text[start + 1 : -1]:
        depth += (char == "{") - (char == "}")
        if depth < 0:
            return None
        if char in " ," and depth == 0:
            names.append(current)
            current = ""
        else:
            current += char
    names = [name for name in (*names, current) if name]
    return (text[:start], names) if names else None
