"""Shared helpers for the research scripts: the board list and where the files are."""

from __future__ import annotations

import csv
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent
DEFAULT_DIR = Path.home() / ".cache" / "kicad-lint" / "corpus"


@dataclass(frozen=True)
class Board:
    project: str
    repo: str
    group: str
    split: str
    file: Path

    @property
    def available(self) -> bool:
        return self.file.is_file()


def boards(split: str | None = None, folder: Path = DEFAULT_DIR) -> list[Board]:
    """All boards of the corpus, or of one split."""
    with (HERE / "corpus.csv").open(encoding="utf-8", newline="") as handle:
        return [
            Board(
                project=row["project"],
                repo=row["repo"],
                group=row["group"],
                split=row["split"],
                file=folder / row["repo"].replace("/", "__") / row["root"],
            )
            for row in csv.DictReader(handle)
            if split in (None, row["split"])
        ]


def run_parallel(function, items, jobs: int = 12, chunk: int = 8) -> list:
    """Map ``function`` over ``items`` in worker processes, keeping the order."""
    with ProcessPoolExecutor(jobs) as pool:
        return list(pool.map(function, items, chunksize=chunk))
