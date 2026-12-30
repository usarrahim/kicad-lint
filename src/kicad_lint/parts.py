"""What the datasheets say about common parts. The numbers are in ``data/parts.toml``."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.resources import files
from typing import Any, NamedTuple

from .model import Part, Pin
from .names import clean


class Range(NamedTuple):
    low: float
    high: float
    page: int


class Level(NamedTuple):
    volts: float
    page: int


class Threshold(NamedTuple):
    volts: float
    supply: float
    page: int


class Order(NamedTuple):
    pins: str
    page: int


@dataclass(frozen=True, slots=True)
class PartData:
    """The limits of one part, or of one pin of it. See the comments in the table."""

    doc: str
    supply: Range | None = None
    supply_max: Level | None = None
    dropout: Level | None = None
    ref: Level | None = None
    ref_to: str = "ground"
    diode: int | None = None
    io_max: Level | None = None
    io_over: Level | None = None
    input_high: Threshold | None = None
    type: str = ""
    threshold: Level | None = None
    drive: Level | None = None
    to92: Order | None = None
    pins: tuple[tuple[str, PartData], ...] = field(default=(), repr=False)

    def source(self, page: int) -> str:
        return f"{self.doc}, page {page}"

    def at(self, pin: Pin) -> PartData:
        """The limits of a pin: its own ones if the table has any, else those of the part."""
        name = clean(pin.name)
        return next((own for pattern, own in self.pins if re.fullmatch(pattern, name)), self)


_KINDS: dict[str, Any] = {
    "supply": Range,
    "supply_max": Level,
    "dropout": Level,
    "ref": Level,
    "io_max": Level,
    "io_over": Level,
    "input_high": Threshold,
    "threshold": Level,
    "drive": Level,
    "to92": Order,
}

# Field names in which people keep the part number, without spaces and punctuation.
_NUMBER_FIELD = re.compile(
    r"mpn|(?:mfr|mfg|man|manufacturer)?(?:part(?:number|no|nr)?|pn)|mfr|mfrno|manref", re.IGNORECASE
)
# Ready-made boards take other voltages than the chip on them.
_BOARD = re.compile(
    r"MODULE|BREAKOUT|BOARD|KIT|PILL|SHIELD|NODEMCU|QWIIC|STEMMA|ADAFRUIT|SPARKFUN|WAVESHARE|XIAO"
    r"|FEATHER|ZERO|SUPER.?MINI|\bGY-?\d|PIN_?(?:HEADER|SOCKET)|HEADER|SOCKETSTRIP",
    re.IGNORECASE,
)


def _read(entry: dict[str, Any], doc: str) -> PartData:
    values = {key: _KINDS[key](*entry[key]) for key in _KINDS if key in entry}
    pins = tuple((name, _read(own, doc)) for name, own in entry.get("pins", {}).items())
    other = {key: entry[key] for key in ("ref_to", "diode", "type") if key in entry}
    return PartData(doc, pins=pins, **values, **other)


@lru_cache(maxsize=1)
def table() -> list[tuple[re.Pattern[str], PartData]]:
    text = files(__package__).joinpath("data", "parts.toml").read_text(encoding="utf-8")
    return [
        (re.compile(rf"(?:{entry['match']})(?!\d)", re.IGNORECASE), _read(entry, entry["doc"]))
        for entry in tomllib.loads(text)["part"]
    ]


@lru_cache(maxsize=20_000)
def find(name: str) -> PartData | None:
    """The data of a part number.

    >>> find("AP2112K-3.3TRG1").supply_max
    Level(volts=6.5, page=3)
    """
    name = name.strip()
    return next((data for pattern, data in table() if pattern.match(name)), None)


def part_numbers(part: Part) -> Iterator[str]:
    """The names of a part: the value, the part number field, then the symbol.

    The symbol does not count if the value names another part.
    """
    yield part.value
    for name, text in part.fields.items():
        if text and _NUMBER_FIELD.fullmatch(re.sub(r"[^a-zA-Z]", "", name)):
            yield text
    value, symbol = _bare(part.value), _bare(part.symbol_name)
    if symbol.startswith(value) or not re.search(r"\d", value):
        yield part.symbol_name


def is_board(part: Part) -> bool:
    """A ready-made board that is named after the chip on it."""
    names = f"{part.value} {part.symbol_name} {part.footprint.partition(':')[2]}"
    return _BOARD.search(names) is not None


def data_for(part: Part) -> PartData | None:
    """What the table knows about a part."""
    if is_board(part):
        return None
    return next(filter(None, map(find, part_numbers(part))), None)


def _bare(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())
