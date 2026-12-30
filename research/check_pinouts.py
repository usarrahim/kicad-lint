"""Compare the pin orders that kicad-lint expects with the symbols in the library of KiCad.

The rule ``wrong-pinout`` says that all single transistors in a package such as SOT-23 have the same
pin order, and that pad 1 of a diode is its cathode. This script counts how many transistors and
footprints of an installed KiCad agree, and lists those that do not.

Usage::

    python check_pinouts.py "C:/Program Files/KiCad/10.0/share/kicad"
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from kicad_lint.model import Net, Part, Pin
from kicad_lint.read.sexpr import Node, parse
from kicad_lint.transistors import roles, usual_order


def children(node: Node, tag: str) -> list[Node]:
    return [item for item in node if isinstance(item, list) and item and item[0] == tag]


def pins(symbol: Node) -> list[tuple[str, str]]:
    """Number and name of every pin, also of the units inside."""
    own = [
        (children(pin, "number")[0][1], children(pin, "name")[0][1])
        for pin in children(symbol, "pin")
    ]
    return own + [pin for unit in children(symbol, "symbol") for pin in pins(unit)]


def transistors(library: Path) -> list[Part]:
    symbols = {str(s[1]): s for s in children(parse(library.read_text(encoding="utf-8")), "symbol")}
    parts = []
    for name, symbol in symbols.items():
        fields = {str(p[1]): str(p[2]) for p in children(symbol, "property")}
        parent = children(symbol, "extends")
        part = Part("Q1", name, f"{library.stem}:{name}", fields.get("Footprint", ""))
        part.description = fields.get("Description", "")
        for number, label in pins(symbols[parent[0][1]] if parent else symbol):
            part.pins.append(Pin(part, number, label, "passive", Net("")))
        parts.append(part)
    return parts


def cathode_pad(footprint: Path) -> str | None:
    """The pad next to the K printed on the board. None if there is no K or other pads."""
    node = parse(footprint.read_text(encoding="utf-8"))
    pads = {str(pad[1]): children(pad, "at")[0][1:3] for pad in children(node, "pad")}
    marks = [children(t, "at")[0][1:3] for t in children(node, "fp_text") if t[2] == "K"]
    if not marks or set(pads) != {"1", "2"}:
        return None
    return min(pads, key=lambda n: math.dist(*(map(float, p) for p in (pads[n], marks[0]))))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("kicad", type=Path, help="the folder with 'symbols' and 'footprints'")
    kicad = parser.parse_args().kicad

    agree: Counter[str] = Counter()
    others = []
    for library in ("Transistor_BJT", "Transistor_FET"):
        for part in transistors(kicad / "symbols" / f"{library}.kicad_sym"):
            found, usual = roles(part), usual_order(part)
            if usual is None or {pin.number for pin in found.values()} != {"1", "2", "3"}:
                continue
            order = "".join(sorted(found, key=lambda role: found[role].number))
            package = re.sub(r"(?<=\d)[-_].*", "", part.footprint.partition(":")[2])
            if order == usual[0]:
                agree[f"{package} {order}"] += 1
            else:
                others.append(f"{part.value} in {package}: {order} and not {usual[0]}")
    print(f"{sum(agree.values())} transistors agree, {len(others)} do not")
    for name, count in agree.most_common():
        print(f"  {name}: {count}")
    for line in others:
        print(f"  ! {line}")

    files = [
        file
        for library in ("Diode_SMD", "Diode_THT", "LED_SMD", "LED_THT")
        for file in (kicad / "footprints" / f"{library}.pretty").glob("*.kicad_mod")
    ]
    marks = Counter(filter(None, map(cathode_pad, files)))
    print(f"K printed on a diode or LED footprint: {marks['1']} at pad 1, {marks['2']} at pad 2")
    return 1 if others or marks["2"] else 0


if __name__ == "__main__":
    sys.exit(main())
