"""Which transistor a part is, and which pin of it does what."""

from __future__ import annotations

import re

from .model import Part, Pin
from .names import clean
from .parts import PartData, data_for, find

_ROLES = {
    "GATE": "G",
    "SOURCE": "S",
    "DRAIN": "D",
    "BASE": "B",
    "EMITTER": "E",
    "COLLECTOR": "C",
}
_N = re.compile(r"(?<![A-Z])N(?:PN|[-_ ]?(?:MOS|FET|CH(?:AN(?:NEL)?)?(?![A-Z])))", re.IGNORECASE)
_P = re.compile(r"(?<![A-Z])P(?:NP|[-_ ]?(?:MOS|FET|CH(?:AN(?:NEL)?)?(?![A-Z])))", re.IGNORECASE)
# Junction FETs, radio transistors and the protected LM395 have orders of their own.
_OWN_ORDER = re.compile(
    r"JFET|junction fet|MMBFJ"
    r"|(?:^|\W)(?:J1\d\d|J20\d|2SK\d+|BF2?[45]\d\d|2SC19[4-7]\d|RD\d\d[HLM]|MRF\d|BLF\d|LM[13]95)",
    re.IGNORECASE,
)

# The usual order of the functions on pins 1, 2 and 3. research/check_pinouts.py compares it with
# the library of KiCad, where all other single transistors have it.
_SMALL = re.compile(
    r"(?:T?SOT-?23(?:-3)?W?|SOT-?323(?:[-_]SC-?70)?|SOT-?(?:523|723|416|346)|SC-?(?:59|70)(?:-3)?)"
    r"(?:_Hand_?soldering)?",
    re.IGNORECASE,
)
_POWER = re.compile(
    r"(?:SOT-?223(?:-3)?|SOT-?89(?:-3)?|TO-?(?:220|247|218|3P)(?:AB|AC)?(?:-3)?|D2?PAK"
    r"|TO-?(?:251|252|262|263)(?:-[23])?)(?:_TabPin[24])?(?:-1EP)?"
    r"(?:_(?:Vertical|Horizontal|TabDown|TabUp|Hand_?soldering))*",
    re.IGNORECASE,
)
_TO92 = re.compile(r"TO-?92L?(?:_(?!.*Stagger).*)?", re.IGNORECASE)


def roles(part: Part) -> dict[str, Pin]:
    """The pins of a single transistor by function: B, C and E or G, D and S. Else empty."""
    found: dict[str, Pin] = {}
    for pin in part.pins:
        name = clean(pin.name)
        role = _ROLES.get(name, name)
        if role in found and found[role].number != pin.number and role not in "CDS":
            return {}
        if role in ("G", "S", "D", "B", "C", "E"):
            found.setdefault(role, pin)
    return found if set(found) in ({"G", "S", "D"}, {"B", "C", "E"}) else {}


def is_fet(part: Part) -> bool:
    return "G" in roles(part)


def by_name(part: Part) -> PartData | None:
    """The data for the value of a part. The symbol does not count."""
    data = find(part.value)
    return data if data and data.type else None


def data(part: Part) -> PartData | None:
    found = data_for(part)
    return found if found and found.type else None


def symbol_side(part: Part) -> str:
    """``n`` or ``p`` as the symbol says it. Empty if it does not say."""
    text = f"{part.symbol_name} {part.description} {part.keywords}"
    n, p = _N.search(text), _P.search(text)
    return "n" if n and not p else "p" if p and not n else ""


def side(part: Part) -> str:
    """``n`` or ``p``. Empty if unknown."""
    known = data(part)
    if known:
        return "n" if known.type in ("nmos", "npn") else "p"
    return symbol_side(part)


def usual_order(part: Part) -> tuple[str, str] | None:
    """The functions of pins 1, 2 and 3 in the package of the part, and where that is from."""
    package = part.footprint.partition(":")[2] or part.footprint
    if _OWN_ORDER.search(f"{part.value} {part.symbol_name} {part.description}"):
        return None
    if "eagle-import" in part.symbol:
        return None  # Eagle numbers the pads as it likes, and the footprint fits the symbol
    known = by_name(part)
    if _TO92.fullmatch(package):
        if known and known.to92:
            return known.to92.pins, known.source(known.to92.page)
        return None
    fet = is_fet(part)
    if _SMALL.fullmatch(package):
        return "GSD" if fet else "BEC", "pin order of the package"
    if _POWER.fullmatch(package) and not (known and known.to92):
        return "GDS" if fet else "BCE", "pin order of the package"
    return None
