"""Understands the many ways people write component values and rail names."""

from __future__ import annotations

import re

_PREFIX = {
    "": 1.0,
    "f": 1e-15,
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
}
_UNITS = {"R": ("ohms", "ohm", "om", "o", "r", "e"), "C": ("f",), "L": ("h",)}

_PACKAGE = re.compile(
    r"[A-Z]{0,3}(01005|0201|0402|0603|0805|1008|1206|1210|1806|1808|1812|1825|2010|2220|2512)",
    re.IGNORECASE,
)
_PLAIN = re.compile(r"(\d+(?:\.\d+)?|\.\d+)([a-zA-Z]*)")
_INSERTED = re.compile(r"(\d+)(meg|[a-zA-Z])(\d+)([a-zA-Z]*)")
_SPLIT = re.compile(r"[\s_/|;:()\[\]<>=,@~±+]+|(?<=[a-zA-Z0-9])-(?=\d)")
_SPACED_UNIT = re.compile(r"(\d)\s+(?=(?:[pnumk]?(?:F|H|ohms?)|[pnuk])(?![a-z]))", re.IGNORECASE)
_GLUED_TAIL = re.compile(  # "22uF25V", "76.8k0.1%", "100nFx50V"
    r"(?<=\d)((?:ohm|[pnumkM](?:F|H)?|[RK]))x?(?=\d+(?:\.\d+)?(?:%|V\b))"
)
_RATING = re.compile(r"(?<![\d.a-zA-Z])(\d+(?:\.\d+)?)\s*V(?:DC)?(?![a-zA-Z0-9])")

# Order codes that carry the value: 0603WAF1002T5E, CL05B104KO5NNNC, CC0603KRX7R9BB104, GRM188R...
_RESISTOR_CODE = re.compile(r"\d{4}W[AG][FJ](\d{3})(\d)T")
_CAPACITOR_CODE = re.compile(
    r"(?:CL\d\d[A-Z]|GR[MT]\w{3}\w\d\w|CC\d{4}\w+?BB|C\d{4}[CX]|CGA\w{5}\d\w)(\d\d)(\d)(?=[A-Z]|$)"
)


def _tidy(text: str) -> str:
    text = text.replace("Â", "").replace("µ", "u").replace("μ", "u")
    text = text.replace("Ω", "ohm").replace("Ω", "ohm")
    text = re.sub(r"(?<![\d.,])(\d{1,3}),(\d{1,2})(?![\d,])", r"\1.\2", text)  # decimal comma
    # The letter O for a zero: 1Ok, 1O0n.
    text = re.sub(r"(?<=\d)O+(?=[kKMnpu\d])", lambda m: "0" * len(m[0]), text)
    text = _SPACED_UNIT.sub(r"\1", text)
    return _GLUED_TAIL.sub(r"\1 ", text)


def _scale(letters: str, kind: str) -> float | None:
    """The factor for the letters behind a number, or None if they are no unit."""
    word = letters
    for unit in _UNITS[kind]:
        if word.lower().endswith(unit):
            word = word[: len(word) - len(unit)]
            break
    if word.lower() == "meg":
        return 1e6
    if kind == "R":
        if word == "K":
            word = "k"
        return _PREFIX.get(word) if word in ("", "u", "m", "k", "M", "G") else None
    if word in ("P", "N", "U") or (word == "M" and kind == "L"):
        word = word.lower()
    return _PREFIX.get(word) if word in ("", "f", "p", "n", "u", "m") else None


def _token(token: str, kind: str) -> float | None:
    inserted = _INSERTED.fullmatch(token)
    if inserted:
        whole, letter, part, tail = inserted.groups()
        if tail and _scale(tail, kind) is None:
            return None
        if kind == "R" and letter in "RrEe":
            return float(f"{whole}.{part}")
        if kind == "L" and letter == "R":  # "4R7" is 4.7 uH on inductors
            return float(f"{whole}.{part}") * 1e-6
        scale = _scale(letter, kind)
        return None if scale is None or scale == 1.0 else float(f"{whole}.{part}") * scale
    plain = _PLAIN.fullmatch(token)
    if not plain:
        return None
    number, letters = float(plain[1]), plain[2]
    if letters:
        scale = _scale(letters, kind)
        return None if scale is None else number * scale
    if kind == "R":
        return number
    if kind == "C":
        if re.fullmatch(r"[1-9]\d[0-7]", token):  # the code printed on capacitors: 104
            return float(token[:2]) * 10.0 ** int(token[2]) * 1e-12
        if 0 < number < 1:  # "0.1" means 0.1 uF
            return number * 1e-6
    return None


def parse_value(text: str, kind: str) -> float | None:
    """Return ohms, farads or henries. ``kind`` is ``R``, ``C`` or ``L``.

    >>> parse_value("4k7 1%", "R")
    4700.0
    """
    if not text:
        return None
    code = _RESISTOR_CODE.search(text) if kind == "R" else None
    if code:
        return float(code[1]) * 10.0 ** int(code[2])
    for token in _SPLIT.split(_tidy(text)):
        if not token or _PACKAGE.fullmatch(token) or "%" in token:
            continue
        if kind == "R" and re.fullmatch(r"R\d+[kKM]?", token):
            token = token[1:]  # "R10K"
        elif kind == "C" and re.match(r"CAP\d", token):
            token = token[3:]
        found = _token(token, kind)
        if found is not None:
            return found
    code = _CAPACITOR_CODE.search(text) if kind == "C" else None
    if code:
        return float(code[1]) * 10.0 ** int(code[2]) * 1e-12
    return None


def parse_rating(text: str) -> float | None:
    """The voltage rating in a value such as ``10uF/25V X7R``."""
    found = _RATING.findall(_tidy(text))
    return float(found[0]) if found else None


_INSERTED_VOLTS = re.compile(r"([+-]?)(?<![\d.])(\d{1,3})V(\d{1,3})(?!\d)", re.IGNORECASE)
_PLAIN_VOLTS = re.compile(
    r"(?:(?<![0-9A-Za-z.])|(?<=USB)|(?<=EXT)|(?<=PWR)|(?<=VCC)|(?<=VDD)|(?<=VIN)|(?<=OUT)|(?<=\bV)"
    r"|(?<=REF)|(?<=SYS)|(?<=LED))"
    r"([+-]?)(\d{1,3}(?:[.,]\d{1,3})?)\s?V(?!CC|DD|SS|EE|BUS|REF|PP|\d)",
    re.IGNORECASE,
)
_POINT_VOLTS = re.compile(
    r"(?<![0-9A-Za-z.])([+-]?)P?(\d{1,2})P(\d{1,2})V(?![0-9A-Za-z])"  # 3P3V
    r"|(?:VCC|VDD)(?:IO|A)?[_-]?()(\d{1,2})[P.](\d{1,2})(?![0-9A-Za-z])",  # VDD3P3, VCC1.2
    re.IGNORECASE,
)
# "5V98" is a 5 V pin with the number 98. Rails with two decimals are below 5 V.
_NUMBERED = re.compile(r"(?<![\d.])(?:[5-9]|\d\d+)V(?!0+(?!\d))\d{2,}", re.IGNORECASE)
_RANGE = re.compile(r"\d\s*(?:-|to|~|\.\.)\s*\d+(?:\.\d+)?\s*V", re.IGNORECASE)


def parse_voltage(name: str) -> float | None:
    """The voltage in a rail name: 3.3 for ``+3V3_MCU``. None if there is none or several."""
    name = name.replace("−", "-").replace("_", "|")
    if _RANGE.search(name) or _NUMBERED.search(name):
        return None
    found: set[float] = set()

    def note(match: re.Match[str], volts: float) -> str:
        before = match.string[: match.start()][-1:]
        # The dash in OUT-5V is no minus sign.
        found.add(-volts if match[1] == "-" and not before.isalnum() else volts)
        return " "

    rest = _INSERTED_VOLTS.sub(lambda m: note(m, float(f"{m[2]}.{m[3]}")), name)
    rest = _POINT_VOLTS.sub(lambda m: note(m, float(f"{m[2] or m[5]}.{m[3] or m[6]}")), rest)
    _PLAIN_VOLTS.sub(lambda m: note(m, float(m[2].replace(",", "."))), rest)
    return found.pop() if len(found) == 1 else None


def say_ohms(value: float) -> str:
    """4700 becomes ``4.7 kΩ``."""
    for limit, unit in ((1e6, "MΩ"), (1e3, "kΩ"), (1.0, "Ω")):
        if value >= limit:
            return f"{value / limit:.3g} {unit}"
    return f"{value * 1e3:.3g} mΩ" if value else "0 Ω"


def say_farads(value: float) -> str:
    """1e-7 becomes ``100 nF``."""
    for limit, unit in ((1e-3, "mF"), (1e-6, "µF"), (1e-9, "nF"), (1e-12, "pF")):
        if value >= limit * 0.9999:
            return f"{value / limit:.3g} {unit}"
    return f"{value:.3g} F"


def say_volts(value: float) -> str:
    """3.3 becomes ``3.3 V``."""
    return f"{value:.3g} V"
