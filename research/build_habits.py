"""Count how people connect the pins of common chips, for the rule ``unusual-pin``.

Only the development boards count, so the validation and test boards stay unseen. Every author
has one vote per chip, however many boards they drew. Forks and copies share a vote, because the
corpus keeps them in one group. A habit goes into the table if at least MIN_AUTHORS use the chip
and at least MIN_SHARE of them agree.

Usage::

    python build_habits.py [--corpus DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from corpus import DEFAULT_DIR, Board, boards, run_parallel
from kicad_lint.circuit import Circuit
from kicad_lint.habits import family, in_use, pins_by_name, ways
from kicad_lint.kinds import Kind
from kicad_lint.read.netlister import load_schematic

MIN_AUTHORS = 9
MIN_SHARE = 0.93
OUT = Path(__file__).parent.parent / "src" / "kicad_lint" / "data" / "habits.json"

# Outputs and general-purpose pins are free to be open.
OUTPUTS = {"output", "open_collector", "open_emitter", "tri_state", "no_connect", "free"}
FREE = re.compile(
    r"(?:GP)?I?O?\d+|P[A-K]?\d+(?:[._]\d+)?|GP(?:IO)?\d.*|IO\d.*|[ABDQY]\d+|\dA|\dY|[AD]\d+/.*"
    r"|[TR]XD?\d*|D?N\.?C\.?\d*"
)
# Other rules look at the capacitors of supplies.
SUPPLY = re.compile(
    r"V(?:CC|DD|IN|BUS|BAT|SS|EE|S|I|O|OUT|REG\w*)\w*|[AD]?GND\w*|V\+|V-|OUT\d?|IN|3V3|5V"
)

Vote = dict[str, tuple[set[str], bool]]


def look(board: Board) -> list[tuple[str, Vote]]:
    """Family and pins of every chip: what each pin is connected to, and whether it may be open."""
    if not board.available:
        return []
    try:
        circuit = Circuit(load_schematic(board.file))
    except Exception as error:
        print(f"{board.project}: {error}", file=sys.stderr)
        return []
    found = []
    for part in circuit.of_kind(Kind.CHIP, Kind.PROTECTION):
        name = family(part)
        if name is None or not 3 <= len(part.pins) <= 120 or not in_use(circuit, part):
            continue
        vote = {}
        for pin, pins in pins_by_name(part).items():
            free = FREE.fullmatch(pin) is not None or all(p.kind in OUTPUTS for p in pins)
            vote[pin] = (set().union(*(ways(circuit, p) for p in pins)), free)
        found.append((name, vote))
    return found


def habits(pin: str, authors: dict[str, list[tuple[set[str], bool]]]) -> dict[str, list[int]]:
    """What nearly all authors do with a pin."""
    count = len(authors)
    if count < MIN_AUTHORS:
        return {}

    def share(way: str) -> int:
        """Authors who do this on at least half of their chips."""
        return sum(sum(way in w for w, _ in v) * 2 >= len(v) for v in authors.values())

    found = {"connected": count - share("open")}
    if sum(free for votes in authors.values() for _, free in votes[:1]) * 2 > count:
        found = {}
    found |= {way: share(way) for way in ("ground", "supply", "down", "up", "capacitor")}
    if SUPPLY.fullmatch(pin) or found["supply"] > 0.3 * count:
        del found["capacitor"]
    return {way: [yes, count] for way, yes in found.items() if yes >= MIN_SHARE * count}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--corpus", type=Path, default=DEFAULT_DIR, help="folder with the boards")
    options = parser.parse_args()

    votes: dict[str, dict[str, dict[str, list]]] = defaultdict(
        lambda: defaultdict(partial(defaultdict, list))
    )
    chosen = boards("dev", options.corpus)
    for board, chips in zip(chosen, run_parallel(look, chosen), strict=True):
        for name, vote in chips:
            for pin, way in vote.items():
                votes[name][pin][board.group].append(way)
    table = {}
    for name in sorted(votes):
        pins = {pin: habits(pin, votes[name][pin]) for pin in sorted(votes[name])}
        pins = {pin: found for pin, found in pins.items() if found}
        if pins:
            table[name] = pins
    lines = [f"  {json.dumps(name)}: {json.dumps(pins)}" for name, pins in table.items()]
    note = "Made by research/build_habits.py. [17, 18] means 17 of 18 authors."
    OUT.write_text(
        f'{{"note": {json.dumps(note)},\n"chips": {{\n' + ",\n".join(lines) + "\n}}\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{len(table)} chips, {sum(map(len, table.values()))} pins, {OUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
