"""Reads the output voltage of fixed regulators from their part numbers."""

from __future__ import annotations

import re
from functools import lru_cache

from .model import Part

# Written out: AMS1117-3.3, "LM1117 3.3V", SPX3819M5-L-3-3, R-78E5.0-0.5, TPS7A2033 (+3.3V_ANA).
_WRITTEN = [
    re.compile(r"R-?78[A-Z]*?(\d{1,2}[.]\d)"),
    re.compile(r"^OKI-78SR-(\d)[./](?=\d)|^OKI-78SR-(\d)_"),
    re.compile(r"(?<![\d.])[-_ (+]*(\d{1,2}[.]\d{1,2})(?=V|T|C|Y|_|-|/|\s|\)|#|A?G|K|$|D|R|I|X)"),
    re.compile(r"-(\d)-(\d)$"),
    re.compile(r"(?<![\dA-Z.])(\d)V(\d)(?!\d)"),
    re.compile(r"(?<![\dA-Z.])()(\d{1,2})V(?![\dA-Z])"),
]

# The voltage is a code inside the part number, in tenths of a volt.
_CODED = [
    re.compile(pattern)
    for pattern in (
        r"^(?:TLV|TPS)7(?:[0-9]{2}|A[02]\d|A[02]\d|B\d\d)(\d\d)5?(?=[A-Z_]|$)",  # TLV75533PDBV
        r"^TLV78(?:4|5)(\d\d)(?=[A-Z_]|$)",
        r"^TLV1117(?:LV)?-?(\d\d)",
        r"^XC6[2-9]\d\d[A-Z](\d\d)[0-9A-Z]",  # XC6206P332MR
        r"^ME6\d{3}[A-Z](\d\d)",  # ME6211C33M5G
        r"^MCP1[78]\d\d[A-Z]*-(\d\d)0",  # MCP1700T-3302E
        r"^RT9\d{3}[A-Z]?-(\d\d)",  # RT9013-33GB
        r"^HT7[1-9](\d\d)",  # HT7333
        r"^NCP1[16]\d\w*?(?:SN|MX|MT|CT)(\d\d)[05]",  # NCP167BMX330TBG
        r"^NCP730\w*?(\d\d)0",
        r"^NCP1117\w*?ST(\d\d)T",
        r"^AP7\d{3}[A-Z]?-(\d\d)",  # AP7361C-33E
        r"^A[PZ]1117\w*-(33|18|25|28|50)",
        r"^LP2985\w*-(\d\d)(?=[A-Z])",
        r"^LDL?1117[A-Z]*(\d\d)",  # LD1117S33TR
        r"^LD(?:39|59|56|K|L|29)\w*?[A-Z]{1,3}(\d\d)-?C?T?R",
        r"^LF(\d\d)(?=_|[A-Z]|$)",
        r"^B[AD](\d\d)[A-Z]C",  # BA33BC0
        r"^TA48M(?:0)?(\d\d)",
        r"^TCR\d[A-Z]{2}(\d\d)",
        r"^(?:WL|DS|SE|SGM|ET|HE|BL|CJ|UZ)\w*?-(\d\d)(?=[A-Z-]|$)",
        r"^HE9073A(\d\d)",
        r"^S-?1\d{3}[A-Z](\d\d)",
    )
]
_LEVELS = {8, 9, 10, 11, 12, 13, 15, 18, 19, 20, 21, 25, 26, 27, 28, 29, 30, 31, 33, 36, 38, 40, 42}
_LEVELS |= {45, 50}

# LM7805, 78L12, L7905. The digits are volts, except for 33.
_SEVENTY_EIGHT = re.compile(r"(?<!\d)(?<!TLV)7([89])[LMST]?(05|06|08|09|10|12|15|18|24|33)(?!\d)")
# Older switchers: LM2596S-5, XL1509-12.
_WHOLE_VOLTS = re.compile(
    r"^(?:LM25[79]\d|LM2596|LM257\d|XL1509|LM108[45]|LM3480|NCP1117|LT1761|LT1964|LM29\d\d|LM340"
    r"|AMS1117|LM1117|LD1117)\w*-(5|12|15)(?=_|$|[A-Z]|\s)"
)
_EXACT = {
    "AP63203": 3.3,
    "AP63205": 5.0,
    "TPS62131": 1.8,
    "TPS62132": 3.3,
    "TPS62133": 5.0,
    "TPS62161": 1.8,
    "TPS62162": 3.3,
    "TPS62163": 5.0,
    "TPS63001": 3.3,
    "TPS63002": 5.0,
    "TPS63031": 3.3,
    "TPS63061": 5.0,
    "TPS610997": 5.0,
    "TPS562203": 3.3,
    "LME78_03": 3.3,
    "LME78_05": 5.0,
    "LME78_12": 12.0,
}
_NEGATIVE = re.compile(r"^(?:LT1964|ADP7182|TPS723|LM299[01]|MAX1735|LT1175)")
_ADJUSTABLE = re.compile(r"ADJ|(?:TLV|TPS)7\w{2,3}0[01](?=[A-Z_]|$)|XX|-AD\b", re.IGNORECASE)
_NOT_AN_OUTPUT = re.compile(
    r"^(?:ADR|REF|MCP15|LM40|TL4|LT1009|MCP4|DS\d|MB\d|INA|OPA)", re.IGNORECASE
)


@lru_cache(maxsize=10_000)
def fixed_output(name: str) -> float | None:
    """The output voltage in a regulator's part number.

    >>> fixed_output("XC6206P332MR")
    3.3
    """
    text = name.strip().upper().replace("\u200e", "")
    if not text or _ADJUSTABLE.search(text) or _NOT_AN_OUTPUT.match(text):
        return None
    volts = _output(text)
    return -abs(volts) if volts is not None and _NEGATIVE.match(text) else volts


def _output(text: str) -> float | None:
    for exact, volts in _EXACT.items():
        if text.startswith(exact):
            return volts
    classic = _SEVENTY_EIGHT.search(text)
    if classic:
        volts = 3.3 if classic[2] == "33" else float(classic[2])
        return -volts if classic[1] == "9" else volts
    whole = _WHOLE_VOLTS.match(text)
    if whole and "." not in text[whole.start(1) :][:3]:
        return float(whole[1])
    for pattern in _CODED:
        coded = pattern.search(text)
        if coded and int(coded[1]) in _LEVELS:
            return int(coded[1]) / 10
    if len(set(re.findall(r"\d+(?:\.\d+)?(?=V\b)", text))) > 1:
        return None  # a description, not a part number
    for pattern in _WRITTEN:
        written = pattern.search(text)
        if written:
            groups = [group for group in written.groups() if group]
            volts = float(".".join(groups)) if len(groups) == 2 else float(groups[0])
            return volts if 0.6 <= volts <= 24 else None
    return None


def part_output(part: Part) -> float | None:
    """The same for a part. The value counts; the symbol only if it names the same part."""
    found = fixed_output(part.value)
    value, symbol = _bare(part.value), _bare(part.symbol_name)
    if found is None and (symbol.startswith(value) or not re.search(r"\d", value)):
        found = fixed_output(part.symbol_name)
    return found


def _bare(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())
