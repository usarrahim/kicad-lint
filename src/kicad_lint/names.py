"""What pin and net names say about their purpose."""

from __future__ import annotations

import re
from functools import lru_cache

from .values import parse_voltage

_MARKUP = re.compile(r"[~_^]\{([^{}]*)\}")
_SEPARATOR = re.compile(r"[\s_/:()\[\]@,]+|\.(?!\d)|(?<!\d)\.|(?<=[A-Z0-9])-(?=[A-Z])")

_GROUND = re.compile(
    r"[A-Z0-9]*(?:GND|GRND)(?:[A-Z]{1,3})?\d*"
    r"|(?:[ADPX]|IO|RF|PLL|DRV)?VSS(?:[A-Z]{1,2}|RF|IO|SMPS|PLL)?\d*"
    r"|EARTH|CHASSIS|SHIELD|SHELL|GROUND|MASSE|0V|RET|RTN|RETURN"
)
# A virtual ground is half the supply voltage.
_VIRTUAL_GROUND = re.compile(r"[QV]GND\d*|VIRTUAL")
_NOT_THE_GROUND = {"DET", "DETECT", "EN", "SENSE", "SNS", "FET", "SW", "CTRL", "MON", "FB", "SEL"}
_PAD = re.compile(
    r"(?:EP|E?PAD|EP[_ ]?PAD|EXP(?:OSED)?[_ ]?(?:PAD)?|THERM(?:AL)?[_ ]?(?:PAD)?|TAB|SLUG|PADDLE"
    r"|DAP|TPAD|PPAD|POWER_?PAD|PWRPD|PWPD|MOUNT(?:ING)?PIN)\d*"
)
_NEGATIVE = re.compile(
    r"-(?:\d|V|BATT?$)|V-|A?VEE|VS-|VCC-$|VDD-$|V?NEG$|VSSN|(?:V?BATT?|B|PACK|PWR|VIN)\w*-$"
)
_NEGATIVE_WORD = re.compile(r"NEG(?:ATIVE)?|MINUS")
_NEGATIVE_VOLTS = re.compile(r"(?:V?NEG|N|M(?=\d\d|5))\d{1,2}V\d{0,2}|VNEG\d*")  # N12V, M15V
_REGULATOR_INPUT = re.compile(r"(?:REG|LDO|BUCK|BOOST|DC_?DC)_?V?IN(?:PUT)?$")
_LETTER_FOR_MINUS = re.compile(r"(?<![A-Z0-9])(?:V?NEG_?|N|M(?=\d\d|5))(?=\d{1,2}V)")

_POWER_WORD = re.compile(
    r"\+?(?:"
    r"(?:[ADPLHBJOU]|IO|DIG|ANA|RF|SW|PA|PLL|USB|ADC|REG|CP|MCU|SPI|SD|LCD|FLASH|DRV|BUCK|EXT)?"
    r"V(?:CC|DD)(?:Q|[A-Z]{1,3}|INT|AUX|CORE|ANA|LDO|SPI|RTC|DRAM|ESP|MCU|USB)?"
    r"(?:\d{1,2}(?:[VP]\d{1,2})?)?[A-Z]{0,2}"
    r"|IOVDD|VIO\d?|VCORE|VCCINT|VCCAUX"
    r"|V?BATT?(?:ERY)?\d?|V?BUS|[AP]?VIN\d?|VSYS|V?SYS|VPWR|PWR|POWER|VSUPPLY|SUPPLY|VMOT(?:ORS?)?|VM\d?"
    r"|VS\d?|VUSB|VEXT|VAUX|VMAIN|VLOGIC|VRAW|VDRIVE|VLED|VPP|VBB|VDC|VREGIN|VPROT|VUNREG|VSTBY|VRTC"
    r"|VBCKP|VBACKUP|VLIPO|VLOAD|VREG|VBUS(?:F|IN|OUT|\d)"
    r")\+?"
    r"|V\+|\+V|B\+|BAT\+|BATT\+|VS\+"
)
_VOLTAGE_WORD = re.compile(
    r"\+?(?:[A-Z]{0,4}\+?\d{1,3}V\d{0,3}(?!CC|DD)[A-Z]{0,5}\d?\+?|[VP]?\d{1,2}\.\d{1,2}V?[A-Z]{0,5}"
    r"|\d{1,2}P\d{1,2}V?)"
)
# Words that turn a rail name into the name of a signal: 3V3_EN, VBAT_SENSE.
_SIGNAL_WORD = re.compile(
    r"N?(?:EN|ENA|ENB|ENABLE|PG|PGOOD|PGD|GOOD|OK|FB|SNS|SENSE|SENS|FAULT|FLT|ON|OFF|CTRL|CTL|MON|DET"
    r"|DETECT|ADC|SEL|GATE|DIV|LX|BST|BOOT|COMP|SS|RT|TRIP|ALERT|STAT|STATUS|INT|MEAS|IMON|VMON|PH|PHASE"
    r"|LEVEL|READ|TEST|REQ|DRV|TX|RX|RST|RESET|IRQ|NTC|TEMP|CHG|DCHG|PWM|LIM|ISET|ADJ|HG|LG|UVLO|OVP"
    r"|PROG|LOW|LVL|TRIG|KILL|WAKE|HOLD|CS|SDA|SCL|CC|SAMPLE|HALF|BTN|BUTTON|KEY|CLK|SYNC|PWDN|SWCLK"
    r"|SWDIO|SWD|SDI|SDO|MISO|MOSI|SCK|PWMA?)\d*[+-]?"
)
# These do so only behind a bare voltage: 3V3_LED is a signal, VDD_LED is a supply.
_WEAK_SIGNAL_WORD = re.compile(
    r"(?:SW|LED|DP|DM|D|K|REF|VREF|P|N|IO|DATA|G|S|IND|SDX|OUT\d|IN\d)\d*[+-]?"
)


# Analog signals: ANALOG_0_10V, 0-5V_IN.
_SIGNAL_RANGE = re.compile(r"(?<![\d.])0[-_ ]\d{1,2}V")


@lru_cache(maxsize=50_000)
def clean(name: str) -> str:
    """Upper-case name without KiCad's text markup: ``V_{CC}`` and ``~{RESET}`` become plain."""
    before = None
    while before != name:
        before, name = name, _MARKUP.sub(r"\1", name)
    return name.strip().upper().replace("−", "-")


@lru_cache(maxsize=50_000)
def _words(name: str) -> tuple[str, ...]:
    return tuple(word for word in _SEPARATOR.split(clean(name)) if word)


@lru_cache(maxsize=50_000)
def is_ground(name: str) -> bool:
    """``GND``, ``AGND``, ``VSS``, ``0V``..."""
    words = _words(name)
    if words == ("0",):
        return True
    return any(_GROUND.fullmatch(word) for word in words) and not any(
        word in _NOT_THE_GROUND or _VIRTUAL_GROUND.fullmatch(word) for word in words
    )


@lru_cache(maxsize=50_000)
def is_pad(name: str) -> bool:
    """A thermal pad under the chip."""
    return bool(_PAD.fullmatch(clean(name)))


@lru_cache(maxsize=50_000)
def is_negative(name: str) -> bool:
    """A negative supply: ``V-``, ``VEE``, ``-12V`` or ``N12V``. Also a return such as ``VIN-``."""
    text, words = clean(name), _words(name)
    if _NEGATIVE.match(text):
        return True
    if text.endswith("-"):
        return is_supply(text.rstrip("-"))
    if any(_SIGNAL_WORD.fullmatch(word) and word != "DRV" for word in words):
        return False
    return any(_NEGATIVE_VOLTS.fullmatch(word) for word in words) or (
        any(_NEGATIVE_WORD.fullmatch(word) for word in words)
        and any(_POWER_WORD.fullmatch(word) for word in words)
    )


@lru_cache(maxsize=50_000)
def rail_voltage(name: str) -> float | None:
    """The voltage in the name of a rail, below zero for ``N12V`` and ``NEG_5V``."""
    if clean(name).endswith("-") or _REGULATOR_INPUT.search(clean(name)):
        return None  # the return of a supply, or what goes into the regulator for this voltage
    volts = parse_voltage(_LETTER_FOR_MINUS.sub("-", clean(name)))
    return -abs(volts) if volts and is_negative(name) else volts


@lru_cache(maxsize=50_000)
def is_supply(name: str) -> bool:
    """A positive supply such as ``VCC``, ``+3V3_MCU`` or ``VBAT``, but not ``3V3_EN``."""
    words = _words(name)
    if is_ground(name) or is_negative(name) or any(_SIGNAL_WORD.fullmatch(w) for w in words):
        return False
    if _SIGNAL_RANGE.search(clean(name)):
        return False
    if any(_POWER_WORD.fullmatch(word) for word in words):
        return True
    return any(_VOLTAGE_WORD.fullmatch(word) for word in words) and not any(
        _WEAK_SIGNAL_WORD.fullmatch(word) for word in words
    )


_CORE = r"(?:CORE|CR|INT|CAP|REG|PLL|_?1[0-2]|1P[0-2]|_?1V[0-2]|OUT)"
# The pins every chip needs before it does anything.
_MAIN_PIN = re.compile(
    rf"\+?(?:[A-Z]{{1,4}}[_-]?)?V_?(?:CC|DD)(?!\w*{_CORE})[A-Z0-9_./()\[\]@+-]*|V\+|\+V|\+?VS\+?|\+VS"
    r"|[AP]?V_?IN_?\d?|VI|VM[AB]?|VMOT|VSUP|VSUPPLY|SUPPLY|VL|VSYS|PVIN\d?|V_?IO"
    r"|\+?(?:3V3|5V|3\.3V|1V8|5V0|12V|2V5)(?:_?IN)?|V5V?(?:_?IN)?"
)
# Supplies that have a special job: battery backup, bus voltage, programming.
_OTHER_PIN = re.compile(
    r"(?:[A-Z0-9]{1,5}_)?(?:V_?BATT?|BATT?(?:ERY)?|V_?BUS|VPP|VRTC|V_?BCKP|VLED|VDRV|VREGIN|REGIN|VBB|VPWR|VPHY)"
    r"(?:_?[A-Z0-9]{1,4})?\+?|\+?V?PWR\w*|SUP\d|IN|AVIN|INPUT|V(?:D|A|P|DC|CI|EXT|MEM|HV|DIGI|PLL|SA)\d{0,2}"
    rf"|\+?(?:[A-Z]{{1,5}}[_-]?)?V_?(?:CC|DD)_?{_CORE}\w*|VCORE|VCCINT\w*"
)
_NO_SUPPLY_PIN = re.compile(
    r"\w*(?:REF|VCAP|VREG_?(?:LX|VOUT|FB)|SENSE|BST|BOOT|BOOST|VCCEN|_EN|_MON|OTP)\w*|V?OUT\w*"
)


@lru_cache(maxsize=50_000)
def is_main_supply_pin(name: str, kind: str) -> bool:
    """The supply a chip cannot work without: ``VCC``, ``VDD``, ``VIN``, ``V+``."""
    text = clean(name)
    if is_ground(name) or is_pad(name) or is_negative(name) or _NO_SUPPLY_PIN.fullmatch(text):
        return False
    return kind in _SUPPLY_KINDS and bool(_MAIN_PIN.fullmatch(text))


@lru_cache(maxsize=50_000)
def is_supply_pin(name: str, kind: str) -> bool:
    """Any positive supply input, also battery backup and bus voltage pins."""
    if is_main_supply_pin(name, kind):
        return True
    text = clean(name)
    if kind != "power_in" or is_ground(name) or is_negative(name) or _NO_SUPPLY_PIN.fullmatch(text):
        return False
    return bool(_OTHER_PIN.fullmatch(text))


_SUPPLY_KINDS = ("power_in", "passive", "unspecified", "input", "bidirectional")
