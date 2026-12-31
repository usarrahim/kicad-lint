"""Draws tiny KiCad schematics for the reader tests."""

from __future__ import annotations

import itertools
from pathlib import Path

ROOT = "00000000-0000-0000-0000-000000000001"
_counter = itertools.count(2)


def uid() -> str:
    return f"00000000-0000-0000-0000-{next(_counter):012d}"


def _pin(
    kind: str, x: float, y: float, name: str, number: str, hide: bool = False, more: str = ""
) -> str:
    hidden = "hide" if hide else ""
    return (
        f"(pin {kind} line (at {x} {y} 0) (length 0) {hidden}"
        f' (name "{name}") (number "{number}") {more})'
    )


def _lib(name: str, units: dict[str, list[str]], power: str = "") -> str:
    bodies = " ".join(f'(symbol "{unit}" {" ".join(pins)})' for unit, pins in units.items())
    return f'(symbol "{name}" {power} (property "Reference" "X") (property "Value" "X") {bodies})'


LIBRARY = " ".join(
    [
        # The resistor has pin 1 at the top and pin 2 at the bottom, 3.81 mm from the centre.
        _lib(
            "Device:R",
            {"R_1_1": [_pin("passive", 0, 3.81, "~", "1"), _pin("passive", 0, -3.81, "~", "2")]},
        ),
        _lib("power:VCC", {"VCC_1_1": [_pin("power_in", 0, 0, "VCC", "1", True)]}, "(power)"),
        # A logic gate in the old style: its supply pins are hidden.
        _lib(
            "test:HIDDEN",
            {
                "HIDDEN_1_1": [
                    _pin("power_in", 0, 10.16, "VCC", "8", True),
                    _pin("power_in", 0, -10.16, "GND", "4", True),
                    _pin("input", -10.16, 0, "A", "1"),
                ]
            },
        ),
        _lib(
            "test:DUAL",
            {
                "DUAL_1_1": [_pin("output", 5.08, 0, "~", "1")],
                "DUAL_2_1": [_pin("output", 5.08, 0, "~", "7")],
                "DUAL_3_1": [_pin("power_in", 0, 5.08, "V+", "8")],
            },
        ),
        _lib(
            "test:NC",
            {"NC_1_1": [_pin("no_connect", 0, 0, "NC", "1"), _pin("input", 0, 0, "IN", "2")]},
        ),
        _lib("test:STACK", {"STACK_1_1": [_pin("passive", 0, 0, "PAD", "[1-3,7]")]}),
        # A pin of a microcontroller with two functions besides its own.
        _lib(
            "test:MCU",
            {
                "MCU_1_1": [
                    _pin(
                        "bidirectional",
                        *(0, 0, "PB6", "42"),
                        more='(alternate "I2C1_SCL" bidirectional line)'
                        ' (alternate "USART1_TX" output line)',
                    )
                ]
            },
        ),
    ]
)


def symbol(
    lib: str,
    ref: str,
    x: float,
    y: float,
    angle: int = 0,
    mirror: str = "",
    value: str | None = None,
    unit: int = 1,
    extra: str = "",
) -> str:
    """Place a symbol. ``PATH`` is replaced by the sheet path when the file is written."""
    turned = f"(mirror {mirror})" if mirror else ""
    return (
        f'(symbol (lib_id "{lib}") (at {x} {y} {angle}) {turned} (unit {unit}) {extra} '
        f'(in_bom yes) (on_board yes) (uuid "{uid()}") '
        f'(property "Reference" "{ref}") (property "Value" "{value or lib.split(":")[1]}") '
        f'(instances (project "t" (path "PATH" (reference "{ref}") (unit {unit})))))'
    )


def resistor(ref: str, x: float, y: float, **options) -> str:
    """A resistor whose pin 1 ends at ``x, y`` and whose pin 2 hangs below it."""
    return symbol("Device:R", ref, x, y + 3.81, **options)


def wire(x1: float, y1: float, x2: float, y2: float, kind: str = "wire") -> str:
    return f'({kind} (pts (xy {x1} {y1}) (xy {x2} {y2})) (uuid "{uid()}"))'


def junction(x: float, y: float) -> str:
    return f'(junction (at {x} {y}) (uuid "{uid()}"))'


def no_connect(x: float, y: float) -> str:
    return f'(no_connect (at {x} {y}) (uuid "{uid()}"))'


def label(text: str, x: float, y: float, kind: str = "label") -> str:
    return f'({kind} "{text}" (at {x} {y} 0) (uuid "{uid()}"))'


def bus_entry(x: float, y: float) -> str:
    """An entry from the wire end at ``x, y`` to a bus 2.54 mm to the right and below."""
    return f'(bus_entry (at {x} {y}) (size 2.54 2.54) (uuid "{uid()}"))'


def sheet(name: str, file: str, pins: dict[str, tuple[float, float]], uuid: str) -> str:
    drawn = " ".join(f'(pin "{text}" input (at {x} {y} 0))' for text, (x, y) in pins.items())
    return (
        f'(sheet (at 100 100) (size 20 20) (uuid "{uuid}") '
        f'(property "Sheetname" "{name}") (property "Sheetfile" "{file}") {drawn})'
    )


def write(path: Path, *items: str, version: int = 20231120, sheet_path: str = "") -> Path:
    """Write one schematic file and return its path."""
    body = "\n".join(items).replace("PATH", f"/{ROOT}{sheet_path}")
    path.write_text(
        f'(kicad_sch (version {version}) (generator "eeschema") (uuid "{ROOT}") (paper "A4") '
        f"(lib_symbols {LIBRARY})\n{body}\n)",
        encoding="utf-8",
    )
    return path
