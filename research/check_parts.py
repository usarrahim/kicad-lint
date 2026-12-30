"""Look every number of the parts table up on its page of the datasheet.

The datasheets belong to their makers, so this repository does not contain them. Download the ones
you want to check into a folder and name each file after the part, for example ``ap2112.pdf`` or
``lm2596.pdf``. The script finds the table entry of every file, reads the pages that the entry
names, and reports each number that is not there.

Usage::

    pip install pypdf
    python check_parts.py --datasheets DIR [--part lm2596] [--show]

With ``--show`` it prints the lines that hold the numbers, so that a person can read them.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import tomllib
from collections import defaultdict
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from pypdf import PdfReader

TABLE = Path(__file__).parent.parent / "src" / "kicad_lint" / "data" / "parts.toml"
LIMITS = (
    "supply",
    "supply_max",
    "dropout",
    "ref",
    "io_max",
    "io_over",
    "input_high",
    "threshold",
    "drive",
)
DIODE = re.compile(r"diode|schottky|rectifier", re.IGNORECASE)
# Document numbers of the makers that print them on the first page, with the revision.
NUMBER = re.compile(r"\b(?:S[A-Z]{3}[A-Z0-9]{3,4}|DS\d{5,8}[A-Z]?)\b")


def numbers(entry: dict[str, Any]) -> Iterator[tuple[str, float, int]]:
    """Name, value and page of everything in an entry."""
    for key in LIMITS:
        *values, page = entry.get(key, [0])
        # A supply that starts at 0 has no minimum, and "per volt of supply" has the supply 1.
        yield from ((key, value, page) for value in values if value not in (0, 1))
    for pin, limits in entry.get("pins", {}).items():
        yield from ((f"{pin} {key}", value, page) for key, value, page in numbers(limits))


def lines_with(text: str, value: float) -> list[str]:
    """The lines that hold a number, in volts or in millivolts."""
    shapes = {f"{value:g}", f"{value:.1f}", f"{value:.2f}", f"{value:.3f}"}
    if value < 1.6:
        shapes.add(f"{value * 1000:g}")
    number = re.compile(
        rf"(?:(?<![\d.])|(?<=\.\.))[±+–−-]?(?:{'|'.join(map(re.escape, shapes))})(?!\d|\.\d)"
    )
    return [" ".join(line.split()) for line in text.splitlines() if number.search(line)]


def has_order(text: str, order: str) -> bool:
    """Whether a page names the pins of a transistor in this order, as letters or as words."""
    names = {
        "E": "emitter",
        "B": "base",
        "C": "collector",
        "S": "source",
        "G": "gate",
        "D": "drain",
    }
    words = r"\W*".join(rf"{n}\W*{names[letter]}" for n, letter in enumerate(order, 1))
    letters = rf"(?<![A-Z]){' ?'.join(order)}(?![A-Z])"
    return bool(re.search(words, text, re.IGNORECASE) or re.search(letters, text))


def check(job: tuple[dict[str, Any], list[Path]]) -> tuple[list[str], list[str]]:
    """What is missing, and the lines that were found."""
    logging.disable(logging.CRITICAL)
    entry, files = job
    missing, shown = [], []
    readers = [PdfReader(file) for file in files]

    def text(page: int) -> str:
        return "\n".join(r.pages[page - 1].extract_text() for r in readers if page <= len(r.pages))

    for what, value, page in numbers(entry):
        found = lines_with(text(page), value)
        shown += [f"  {what} {value:g}, page {page}: {line[:110]}" for line in found[:2]]
        if not found:
            missing.append(f"{what} {value:g} is not on page {page}")
    if "diode" in entry and not DIODE.search(text(entry["diode"])):
        missing.append(f"no diode on page {entry['diode']}")
    if "to92" in entry:
        order, page = entry["to92"]
        if not has_order(text(page), order):
            shown.append(f"  look at the drawing on page {page}: the pin order should be {order}")
    number = NUMBER.search(entry["doc"])
    if number and number[0] not in re.sub(r"\s", "", "".join(text(page) for page in (1, 2, 3))):
        missing.append(f"the file may be another revision than {number[0]}")
    return missing, shown


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--datasheets", type=Path, required=True, help="folder with PDF files")
    parser.add_argument("--part", default="", help="check only the files that start like this")
    parser.add_argument("--show", action="store_true", help="print the lines with the numbers")
    options = parser.parse_args()

    entries = tomllib.loads(TABLE.read_text(encoding="utf-8"))["part"]
    files: dict[int, list[Path]] = defaultdict(list)
    for file in sorted(options.datasheets.glob(f"{options.part}*.pdf", case_sensitive=False)):
        for index, entry in enumerate(entries):
            if re.match(rf"(?:{entry['match']})(?!\d)", file.stem, re.IGNORECASE):
                files[index].append(file)
                break
    jobs = [(entries[index], found) for index, found in sorted(files.items())]
    wrong = 0
    with ProcessPoolExecutor() as pool:
        for (entry, found), (missing, shown) in zip(jobs, pool.map(check, jobs), strict=True):
            if missing or options.show:
                print(f"{entry['doc']} ({', '.join(file.name for file in found)})")
            for line in shown if options.show else []:
                print(line)
            for line in missing:
                print(f"  ! {line}")
            wrong += bool(missing)
    print(f"{len(jobs)} of {len(entries)} entries checked, {wrong} with a problem")
    if not options.part:
        without = [entry["match"] for index, entry in enumerate(entries) if index not in files]
        print(f"no datasheet for: {', '.join(without) or 'none'}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
