"""Build ``corpus.csv``: the pinned list of boards and the development/validation/test split.

The split was fixed before any rule was written. It works on *groups*, not on boards:

* all boards of one GitHub account stay together, because people reuse their own blocks;
* boards that share most of their (reference, value, symbol) triples stay together even
  when they belong to different accounts, because forks and copies would leak otherwise.

Usage::

    python build_corpus.py --tables DIR [--development-groups FILE] --out corpus.csv

``DIR`` holds the ``projects`` and ``components`` tables of the open-schematics-graph data set.
``FILE`` lists project ids that somebody already looked at. Their groups go to development.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

SALT = "kicad-lint/split/1"
SHARES = (("dev", 60), ("val", 20), ("test", 20))
COPY_SIMILARITY = 0.5
MIN_COMMON_PARTS = 8


class Groups:
    """Plain union-find over strings."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, item: str) -> str:
        root = item
        while self.parent.setdefault(root, root) != root:
            root = self.parent[root]
        while self.parent[item] != root:
            self.parent[item], item = root, self.parent[item]
        return root

    def join(self, a: str, b: str) -> None:
        first, second = sorted((self.find(a), self.find(b)))
        self.parent[second] = first


def similar_pairs(parts: dict[str, set[tuple[str, str, str]]]) -> list[tuple[str, str]]:
    """Return pairs of boards whose part lists overlap enough to be the same design."""
    index: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for board, triples in parts.items():
        for triple in triples:
            index[triple].append(board)
    common: Counter[tuple[str, str]] = Counter()
    for boards in index.values():
        if 1 < len(boards) <= 60:
            boards = sorted(boards)
            for i, a in enumerate(boards):
                for b in boards[i + 1 :]:
                    common[a, b] += 1
    pairs = []
    for (a, b), count in common.items():
        smaller = min(len(parts[a]), len(parts[b]))
        if count >= MIN_COMMON_PARTS and count / smaller >= COPY_SIMILARITY:
            pairs.append((a, b))
    return pairs


def split_of(group: str) -> str:
    bucket = int(hashlib.sha256(f"{SALT}:{group}".encode()).hexdigest(), 16) % 100
    for name, share in SHARES:
        if bucket < share:
            return name
        bucket -= share
    raise AssertionError("shares must add up to 100")


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("--tables", type=Path, required=True)
    cli.add_argument("--development-groups", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()

    con = duckdb.connect()
    projects = con.execute(
        "select project_id, repo_full_name, commit_sha, root_sch_rel_path, license_spdx "
        "from read_parquet(?) order by project_id",
        [str(args.tables / "projects.parquet")],
    ).fetchall()
    parts: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    for board, reference, value, symbol in con.execute(
        "select project_id, reference, value, lib_id from read_parquet(?) where not is_power",
        [str(args.tables / "components.parquet")],
    ).fetchall():
        parts[board].add((reference, value, (symbol or "").rpartition(":")[2]))

    owner = {row[0]: row[1].split("/")[0].lower() for row in projects}
    groups = Groups()
    copies = similar_pairs(parts)
    for a, b in copies:
        groups.join(owner[a], owner[b])

    seen = set()
    if args.development_groups:
        for line in args.development_groups.read_text(encoding="utf-8").splitlines():
            board = line.strip()
            if board and not board.startswith("#"):
                if board not in owner:
                    raise SystemExit(f"unknown project id: {board}")
                seen.add(groups.find(owner[board]))

    counts: Counter[str] = Counter()
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["project", "repo", "commit", "root", "license", "group", "split"])
        for board, repo, commit, root, licence in projects:
            group = groups.find(owner[board])
            split = "dev" if group in seen else split_of(group)
            counts[split] += 1
            writer.writerow([board, repo, commit, root, licence, group, split])

    sizes = Counter(groups.find(o) for o in owner.values())
    print(f"{len(projects)} boards, {len(set(owner.values()))} accounts, {len(sizes)} groups")
    print(f"{len(copies)} copied board pairs, largest group {sizes.most_common(3)}")
    print(dict(counts))


if __name__ == "__main__":
    main()
