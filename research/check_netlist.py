"""Compare our netlister with ``kicad-cli`` on the corpus.

The open-schematics-graph data set stores the nets that ``kicad-cli 10.0.8`` produced for every
board. This script rebuilds the nets with our reader and counts how often both agree.

Usage::

    python check_netlist.py --tables DIR [--split dev] [--show N]
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from corpus import Board, boards, run_parallel
from kicad_lint.read.netlister import load_schematic, unescape

Nets = dict[frozenset[tuple[str, str]], str]


def our_nets(board: Board) -> tuple[Nets, float, str]:
    started = time.perf_counter()
    try:
        design = load_schematic(board.file)
    except Exception as error:  # a crash is a result here
        return {}, 0.0, f"{type(error).__name__}: {error}"
    nets = {frozenset((p.part.ref, p.number) for p in net.pins): net.name for net in design.nets}
    return nets, time.perf_counter() - started, "; ".join(design.problems[:2])


def kicad_nets(tables: Path) -> dict[str, Nets]:
    found: dict[str, dict[str, tuple[str, set[tuple[str, str]]]]] = defaultdict(dict)
    rows = duckdb.connect().execute(
        "select project_id, net_code, net_name, reference, pin_number from read_parquet(?) "
        "where not is_power_symbol and net_code is not null and reference not like '#%'",
        [str(tables / "pins.parquet")],
    )
    for project, code, name, ref, number in rows.fetchall():
        found[project].setdefault(code, (name, set()))[1].add((ref, number))
    return {
        project: {frozenset(pins): name for name, pins in nets.values()}
        for project, nets in found.items()
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("--tables", type=Path, required=True)
    cli.add_argument("--split", choices=("dev", "val", "test"))
    cli.add_argument("--show", type=int, default=0, help="describe this many differing boards")
    args = cli.parse_args()

    truth = kicad_nets(args.tables)
    chosen = [b for b in boards(args.split) if b.available and b.project in truth]
    results = run_parallel(our_nets, chosen)

    count: Counter[str] = Counter()
    seconds, differing = 0.0, []
    for board, (ours, spent, note) in zip(chosen, results, strict=True):
        theirs = truth[board.project]
        # Compare the pins both sides know, so that a data set gap is not counted as a net error.
        known = set().union(*theirs) if theirs else set()
        cut = {frozenset(pins & known): name for pins, name in ours.items()}
        cut.pop(frozenset(), None)
        same = theirs.keys() & cut.keys()
        seconds += spent
        count["boards"] += 1
        count["nets"] += len(theirs)
        count["same nets"] += len(same)
        count["same names"] += sum(unescape(theirs[pins]) == cut[pins] for pins in same)
        count["our pins"] += len(set().union(*ours)) if ours else 0
        count["pins"] += len(known)
        count["shared pins"] += len(known & set().union(*ours)) if ours else 0
        if len(same) == len(theirs):
            count["identical boards"] += 1
        else:
            differing.append((len(theirs) - len(same), len(theirs), board.project, note))
    print(f"boards           {count['boards']}")
    print(
        f"identical boards {count['identical boards']} "
        f"({count['identical boards'] / count['boards']:.2%})"
    )
    print(
        f"identical nets   {count['same nets']} of {count['nets']} "
        f"({count['same nets'] / count['nets']:.3%})"
    )
    print(f"same net name    {count['same names'] / max(1, count['same nets']):.2%}")
    print(f"pins found       {count['shared pins']} of {count['pins']}, ours {count['our pins']}")
    print(f"time per board   {seconds / count['boards']:.3f} s")
    for line in sorted(differing, reverse=True)[: args.show]:
        print("  ", *line)
    if args.show:
        print("small differences:")
        for line in sorted(differing)[: args.show]:
            print("  ", *line)


if __name__ == "__main__":
    main()
