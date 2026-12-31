"""Decides what a part is: a resistor, a chip, a connector..."""

from __future__ import annotations

import re
from enum import StrEnum

from .model import Part
from .names import clean, is_ground, is_supply_pin
from .values import parse_value


class Kind(StrEnum):
    RESISTOR = "resistor"
    CAPACITOR = "capacitor"
    INDUCTOR = "inductor"
    FERRITE = "ferrite bead"
    DIODE = "diode"
    ZENER = "Zener diode"
    TVS = "TVS diode"
    LED = "LED"
    PROTECTION = "ESD protection"
    TRANSISTOR = "transistor"
    OPTOCOUPLER = "optocoupler"
    CHIP = "chip"
    MODULE = "module"
    CONNECTOR = "connector"
    SWITCH = "switch"
    JUMPER = "jumper"
    NET_TIE = "net tie"
    FILTER = "EMI filter"
    FUSE = "fuse"
    CRYSTAL = "crystal"
    BATTERY = "battery"
    RELAY = "relay"
    MOTOR = "motor"
    SPEAKER = "speaker"
    TRANSFORMER = "transformer"
    POTENTIOMETER = "potentiometer"
    THERMISTOR = "thermistor"
    VARISTOR = "varistor"
    SENSOR = "two-pin sensor"
    ANTENNA = "antenna"
    TEST_POINT = "test point"
    MECHANICAL = "mechanical"
    OTHER = "other"


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


_SMART_LED = _words(
    r"ws28\d\d|sk68|sk98|sk69|apa-?10\d|neo_?pixel|xl-\d{4}rgbc|dy-s1515|^pixel$|led_rgb_sk|sj68\d\d"
)

# Looked up in this order against the symbol name.
_BY_SYMBOL: list[tuple[Kind, re.Pattern[str]]] = [
    (
        Kind.MECHANICAL,
        _words(
            r"mounting_?\s?hole|fiducial|^fidu|logo|heat_?sink|_stab$|stabilizer|^hole|^nut$|standoff"
            r"|housing|enclosure|^mechanical|tooling|mouse_?bite|artwork|graphic|^via"
        ),
    ),
    (Kind.NET_TIE, _words(r"net[-_ ]?tie")),
    (
        Kind.FILTER,
        _words(
            r"^c_feedthrough|filter_emi_(?:c|clc|lcl)$|emi_filter_(?:c|clc|lcl)$|(?:^|_)nfm\d\d|^yff\d"
        ),
    ),
    (Kind.TEST_POINT, _words(r"test_?\s?(?:point|pad)|^tp\d*$|probe|harwin_s1751|^testpoint")),
    (Kind.JUMPER, _words(r"jumper|^jp_|^sj(?:_|\d?$)")),
    (
        Kind.MODULE,
        _words(
            r"arduino_?(?:uno|nano|mega|micro|pro|leonardo|due|zero|mkr)|pi[-_ ]?pico|evb[-_]pico"
            r"|^pico(?:[-_ ]?2)?(?:[-_ ]?w)?$|pyboard|beagle|^gy-?[a-z]{0,4}\d\d"
            r"|rp2040[-_ ]?zero|node[-_ ]?mcu|dev_?(?:kit|board|module)|xiao|teensy"
            r"|pro[-_ ]?micro|nice[-_! ]{0,2}nano"
            r"|black_?pill|blue_?pill|esp32-?cam|mikroe|_click|daisy|pol[ou]lu|dc-dc-|radxa_cm|^cm[345]|compute_?module"
            r"|^rpi[-_ ]?(?:cm|zero|pico)"
            r"|jetson|feather|super_?mini|wemos|^d1_mini|nucleo|trinket|qt_?py|stepstick|breakout"
            r"|raspberrypi-zero|^hlk-|hc-?sr0|dfplayer|[-_ ](?:module|board|carrier)$|^module"
            r"|elite-?[cp]i?|kb2040|mini[-_ ]?esp32"
            r"|sea-?picro|bonsai|itsybitsy|lolin|ttgo|(?:^|[-_ ])stamp(?![a-z])|^wt32"
            r"|^m5stack|^m5stamp|^lilygo|^heltec|^mh-cd42"
        ),
    ),
    (
        Kind.CONNECTOR,
        _words(
            r"^conn(?:_|$)|connector|screw_?terminal|barrel_?jack|audio_?jack|^type[-_ ]?c|hdmi"
            r"|^usb[-_ ]?(?:[abc3]|micro|mini|otg)(?![a-z]*lc)|rj-?45|rj-?11|^sma(?:_|-|$|\d)|coax"
            r"|sd_?card|header|_?terminal|^fpc|^ffc|^jst"
            r"|^d[abe]\d+_|raspberry_pi_(?:\d|b|gpio)|pogo|edge_?connector|u\.?fl|ipex|^jack|dc_?jack"
            r"|phone_?jack|sim_?card|grove|qwiic|stemma|tag-?connect|_plug|receptacle|simple_add_?on"
            r"|^bus_|^pad_?\d|^db\d|-db25|usb_c|^arj[mp]?\d|^h[ry]9[1367]\d"
        ),
    ),
    (Kind.SPEAKER, _words(r"buzzer|speaker|piezo|^mic(?:rophone)?(?:_|$)")),
    (Kind.CRYSTAL, _words(r"crystal|xtal|resonator|^abm\d|^abs\d\d|^ecs-\d+-|^nx\d{4}|^fa-\d{3}")),
    (Kind.RELAY, _words(r"relay|^g5|^g6k|^srd-|^hf\d\d|sanyou")),
    (
        Kind.OPTOCOUPLER,
        _words(
            r"^pc8\d\d|^ltv-?\d|^el\d{3,4}|^4n\d\d|^6n13\d|^tlp\d|^hcpl|^ps2\d{3}|^ct\d{4}|^moc\d"
            r"|opto|^h11|^cny\d|^cpc\d|^sfh6\d|^vo\d{3}|^tcmt|^tcet|^acpl"
        ),
    ),
    (
        Kind.PROTECTION,
        _words(
            r"usblc6|^srv05|^tpd\d|^prtr5v|^sp05\d|^sp30\d|^nup\d|^esda\d|^ip4\d{3}|^rclamp|^pesd\dv\d[lsu]\d"
            r"|^emif\d|^tvs\d{3,4}|^usb6b|^cdsot|^sm712|^psm712|^ecmf|^tpdxe|^rlsd|^nzqa|^sn65220|^dvin"
        ),
    ),
    (
        Kind.TVS,
        _words(
            r"tvs|^sm[abcf]j?\d|^smaj|^smbj|^smcj|^smdj|^smf\d|^p[46]\w*\d|^pesd|^esd|^lesd|transil|^sd0\d|^sd1\d"
            r"|^uclamp|^5kp|^1\.5ke|^sod\d+.*esd|esd$"
        ),
    ),
    (
        Kind.ZENER,
        _words(r"zener|^bzx|^bzt|^bzv|^mm[sb]?z\d|^mmsz|^szmm|^mm\dz|^1n47\d\d|^1n5[29]\d\d|^1smb"),
    ),
    (
        Kind.DIODE,
        _words(
            r"^d$|^d_(?!latch|flip)|^diode|1n4148|1n400\d|1n58\d\d|1n914|^1n\d{4}|^ss\d{2,3}[a-z]*$|^sk\d{2}(?!\d)|^bat\d{2}"
            r"|^bav\d|^baw\d|^bas\d|schottky|^b\d{3}[a-z]|^mbr|^mbra|^us1|^es\d[a-z]|^rs\d[a-z]|^m7$|^s\d[a-m]$"
            r"|^sb\d{3}|^pmeg|^rb\d{3}|^nsr|^sr\d{3}|bridge|^db\d{3}|^mb\d[fs]|^stps|^v\d+p\d+|^sbr|^dfl"
        ),
    ),
    (Kind.LED, _words(r"(?:^|[^a-z])led(?:[^a-z]|$)|^lt[rs]t|^kpt|^19-2\d")),
    (
        Kind.TRANSISTOR,
        _words(
            r"^q_|mosfet|^[np]_?mos|^npn|^pnp|^[np]-?(?:fet|channel)|^2n\d{3,4}|^bc\d{3}|^mmbt|^bss\d|^ao[a-z]?\d{4}"
            r"|^irf|^irl|^si\d{4}[a-z]|^dmg\d|^dmp\d|^dmn\d|^fdn\d|^fds\d|^ntr\d|^ss80[58]0|^s80[58]0|^s90\d\d"
            r"|^tip\d|^bd\d{3}|^bcx|^bcp|^pmv\d|^sq\d{4}|^csd\d|^fqp|^stp\d|^pmbt|^dtc|^dta|^pdt[ac]|^umh|^2sk|^2sc"
            r"|^2sa|^bsz|^bsc\d|^nx7002|^2sj|^ste?d\d|^nce|^wsf|^hy\d{4}|jfet|igbt|transistor|^mmdt|^fmmt"
        ),
    ),
    (Kind.FUSE, _words(r"fuse|^ptc|^0zc|^mf-(?:sm|r|ms|psmf|nsmf)|^0ser|^1206l|^smd\d{4}p")),
    (
        Kind.POTENTIOMETER,
        _words(r"potentiometer|trimmer|^r_?pot|^pot(?:_|$)|_pot$|fader|trimpot|^3296|^ptn09"),
    ),
    (Kind.THERMISTOR, _words(r"thermistor|^ntc|_ntc|^rt[hd]\b|^ncp\d\dx|^mf52|^mf58")),
    (Kind.VARISTOR, _words(r"varistor|^mov\d*$|gdt|gas_?discharge|spark_?gap")),
    (Kind.SENSOR, _words(r"photo|^ldr|^r_photo|reed|hall_switch|^d_photo")),
    (Kind.BATTERY, _words(r"battery|^cr\d{4}|18650|solar_?cell|^bat(?:_|$)|coin_?cell|^cell$")),
    (Kind.MOTOR, _words(r"^motor|stepper_motor|servo|^fan(?:_|$)|solenoid|electromagnet")),
    (
        Kind.TRANSFORMER,
        _words(r"transformer|common_?mode|choke_common|^acm\d|^dlw|^we-cnsw|^cmc|coupled"),
    ),
    (Kind.ANTENNA, _words(r"antenna|^ant(?:_|$)|_ant$")),
    (
        Kind.FERRITE,
        _words(r"ferrite(?!.*choke_common)|^blm\d|bead|^mpz\d|^fb(?:_|$)|^upz\d|^gz\d{4}"),
    ),
    (
        Kind.SWITCH,
        _words(
            r"^sw(?:_|\d|$)|switch(?!ing|.*(?:load|regulator))|push_?button|^key(?:sw|_|$)|button|^tact|encoder"
            r"|^mx[-_\d]|choc|^ts-?\d{3,4}|^ec_sw|^dtsm|^kmr|^evq|^skr|^pts\d|dip_?sw|^ec11|joystick|reed_sw"
        ),
    ),
    (
        Kind.INDUCTOR,
        _words(r"^l$|^l_|^inductor|choke|^ind(?:_|$)|^srn\d|^xal\d|^xfl\d|^swpa|^sdcl|^ihlp|^fxl"),
    ),
    (
        Kind.CAPACITOR,
        _words(
            r"^c$|^c_|^cp$|^cp[-_]|^cap(?:_|$|acitor)|^c-|_cap_|^cpol|supercap|^c-?eu|^c-?us|^cl\d\d[ab]"
        ),
    ),
    (
        Kind.RESISTOR,
        _words(
            r"^r$|^r_|^r-|^res(?:_|$|istor)|_res_|shunt|^rn\d*_|^r-?eu|^r-?us|^device_r$|^\d{4}wa[fg]"
        ),
    ),
]

_MODULE = dict(_BY_SYMBOL)[Kind.MODULE]
# Chips that are also sold on a small board under the same name, and the most pins such a board has.
_ON_SMALL_BOARD = (
    (_words(r"a4988|drv88(?:24|25|34)|tmc2\d{3}"), 18),
    (_words(r"mpu[-_ ]?\d{4}|nrf24l01"), 10),
)
# Chips that also come on a development board. Only the board has a pin for 5 V.
_MCU = _words(r"esp-?(?:32|8266|wroom|12)|rp2040|rp2350|stm32|atmega|nrf5\d|samd")
_BOARD_SUPPLY = {"VIN", "5V", "+5V", "5V0", "VSYS", "RAW", "VUSB"}
# The pins of a ready-made converter.
_CONVERTER_PINS = re.compile(r"V?(?:IN|OUT)[+-]|B(?:AT)?[+-]|GND|EN")
# Diode arrays that people number like chips.
_ARRAY = _words(
    r"usblc6|srv05|prtr5v|^sp05\d|^sp30\d|^nup\d|^esda\d|^ip42\d\d|^rclamp|^pesd|^cdsot|^ecmf"
    r"|^usb6b|^tpd\d+e|^tpd[248]s0(?:09|12)|^sm712|^emif\d"
)
# Parts with a U in front that only hold or lead to something else. ARJM and HR911 are LAN sockets
# with a transformer inside.
_CONNECTOR = _words(r"connector|socket|^arj[mp]?\d|^h[ry]9[1367]\d")

_LIBRARIES = {
    "Connector": Kind.CONNECTOR,
    "Connector_Generic": Kind.CONNECTOR,
    "Connector_Generic_MountingPin": Kind.CONNECTOR,
    "Connector_Audio": Kind.CONNECTOR,
    "Connector_Generic_Shielded": Kind.CONNECTOR,
    "Mechanical": Kind.MECHANICAL,
    "Switch": Kind.SWITCH,
    "Jumper": Kind.JUMPER,
    "Diode": Kind.DIODE,
    "Transistor_FET": Kind.TRANSISTOR,
    "Transistor_BJT": Kind.TRANSISTOR,
    "Transistor_Array": Kind.TRANSISTOR,
    "Transistor_IGBT": Kind.TRANSISTOR,
    "Relay": Kind.RELAY,
    "Relay_SolidState": Kind.OPTOCOUPLER,
    "Isolator": Kind.OPTOCOUPLER,
    "Motor": Kind.MOTOR,
    "Transformer": Kind.TRANSFORMER,
    "MCU_Module": Kind.MODULE,
    "Oscillator": Kind.CHIP,
}

_PREFIX = re.compile(r"[A-Za-z]+")
_TWO_PIN_PREFIX = {
    "R": Kind.RESISTOR,
    "C": Kind.CAPACITOR,
    "L": Kind.INDUCTOR,
    "FB": Kind.FERRITE,
    "D": Kind.DIODE,
    "LED": Kind.LED,
    "F": Kind.FUSE,
    "Y": Kind.CRYSTAL,
    "BT": Kind.BATTERY,
    "BAT": Kind.BATTERY,
    "BZ": Kind.SPEAKER,
    "LS": Kind.SPEAKER,
    "TH": Kind.THERMISTOR,
    "NTC": Kind.THERMISTOR,
    "M": Kind.MOTOR,
}
_ANY_PREFIX = {
    "J": Kind.CONNECTOR,
    "P": Kind.CONNECTOR,
    "CN": Kind.CONNECTOR,
    "CON": Kind.CONNECTOR,
    "CONN": Kind.CONNECTOR,
    "USB": Kind.CONNECTOR,
    "SW": Kind.SWITCH,
    "S": Kind.SWITCH,
    "BTN": Kind.SWITCH,
    "MX": Kind.SWITCH,
    "KEY": Kind.SWITCH,
    "TP": Kind.TEST_POINT,
    "H": Kind.MECHANICAL,
    "MH": Kind.MECHANICAL,
    "FID": Kind.MECHANICAL,
    "LOGO": Kind.MECHANICAL,
    "JP": Kind.JUMPER,
    "SJ": Kind.JUMPER,
    "NT": Kind.NET_TIE,
    "Q": Kind.TRANSISTOR,
    "T": Kind.TRANSFORMER,
    "TR": Kind.TRANSFORMER,
    "K": Kind.RELAY,
    "RL": Kind.RELAY,
    "RLY": Kind.RELAY,
    "RV": Kind.POTENTIOMETER,
    "VR": Kind.CHIP,
    "RN": Kind.RESISTOR,
    "RP": Kind.RESISTOR,
    "LED": Kind.LED,
    "D": Kind.DIODE,
    "AE": Kind.ANTENNA,
    "ANT": Kind.ANTENNA,
    "U": Kind.CHIP,
    "IC": Kind.CHIP,
    "REG": Kind.CHIP,
    "X": Kind.CONNECTOR,
    "EXT": Kind.CONNECTOR,
    "UEXT": Kind.CONNECTOR,
    "HDR": Kind.CONNECTOR,
    "HEADER": Kind.CONNECTOR,
    "JTAG": Kind.CONNECTOR,
    "SWD": Kind.CONNECTOR,
    "SAO": Kind.CONNECTOR,
}
_GUARD = re.compile(r"(?:esd|tvs|surge|transient).{0,30}(?:protect|suppress|diode|array)")
_NO_GUARD = re.compile(
    r"transceiver|translator|level|driver|switch|sensor|converter|regulator|interface|controller|gate"
    r"|buffer|amplifier|isolat|receiver|bridge"
)
_DISPLAY = re.compile(r"oled|ssd13\d\d|sh110\d|tft|lcd|st77\d\d|gc9a01|ili9\d|e-?paper|epd", re.I)
_BOARD = re.compile(
    r"(?<!RF_)Module|PinHeader|PinSocket|Breakout|DEV_?KIT|(?:S2|S3|C3|C6|H2|RP\d{4})[-_]?(?:ZERO|TINY)"
    r"|XIAO|QT_?PY",
    re.IGNORECASE,
)
_BOARD_LIBRARY = re.compile(r"node-?mcu|(?<!RF_)modules$", re.IGNORECASE)
# Makers of ready-made boards. SparkFun-IC-Power_... is a chip from their Eagle library.
_BOARD_MAKER = re.compile(r"adafruit|waveshare|pimoroni|sparkfun(?!-)", re.IGNORECASE)
_BOARD_TEXT = re.compile(r"development (?:board|kit)|breakout|dev ?board|compute module", re.I)
_RADIO_MODULE = re.compile(
    r"WROOM|WROVER|MINI-1|ESP-?(?:12|07|01)|MDBT|NINA|^E73|RAK\d|SX12|RFM\d", re.IGNORECASE
)
_RESCUED = re.compile(r"^.*-rescue_|[-_]rescue[-_].*$", re.IGNORECASE)
_CHIP_LIKE = {"DIN", "DOUT", "DI", "DO", "CIN", "SDI", "CLK", "DATA"}


def _is_small_board(part: Part, symbol: str, pins: int) -> bool:
    """A ready-made board that carries the name of its chip."""
    names = {clean(pin.name) for pin in part.pins}
    if {"IN+", "OUT+"} <= {name.lstrip("V") for name in names}:
        return all(_CONVERTER_PINS.fullmatch(name) for name in names)
    if pins >= 15 and names & _BOARD_SUPPLY:
        bare = part.footprint.startswith("RF_Module:") and _RADIO_MODULE.search(part.footprint)
        return not bare and bool(_MCU.search(f"{symbol} {part.value}"))
    return any(
        pins <= most and (chip.search(symbol) or chip.search(part.value))
        for chip, most in _ON_SMALL_BOARD
    )


def kind_of(part: Part) -> Kind:
    """Judge by the symbol first, then by the reference and the pins."""
    library, _, symbol = part.symbol.rpartition(":")
    symbol = _RESCUED.sub("", symbol)
    match = _PREFIX.match(part.ref)
    prefix = match[0].upper() if match else ""
    pins = len({pin.number for pin in part.pins})
    powered = any(is_supply_pin(pin.name, pin.kind) and pin.name for pin in part.pins)

    if _SMART_LED.search(symbol) or (prefix in ("D", "LED") and _SMART_LED.search(part.value)):
        return Kind.CHIP  # addressable LEDs have a controller inside
    if library in _LIBRARIES and library not in ("Diode",):
        found = _LIBRARIES[library]
        if found is Kind.CONNECTOR and re.search(r"test_?point", symbol, re.IGNORECASE):
            return Kind.TEST_POINT
        if not (found is Kind.OPTOCOUPLER and powered):  # digital isolators are chips
            return found
    found = Kind.OTHER
    if prefix in ("U", "IC") and _is_small_board(part, symbol, pins):
        found = Kind.MODULE
    elif prefix not in ("U", "IC") or not powered or pins < 5:
        for kind, pattern in _BY_SYMBOL:
            if pattern.search(symbol):
                found = kind
                break
    elif _MODULE.search(symbol) or _MODULE.search(part.value):
        found = Kind.MODULE
    elif _CONNECTOR.search(symbol):
        found = Kind.CONNECTOR
    elif pins <= 12 and (_ARRAY.search(symbol) or _ARRAY.search(part.value)):
        found = Kind.PROTECTION

    if found is Kind.LED and (powered or _CHIP_LIKE & {clean(pin.name) for pin in part.pins}):
        return Kind.CHIP  # addressable LEDs have a controller inside
    if found is Kind.DIODE and prefix in ("U", "IC") and pins > 2 and powered:
        return Kind.CHIP
    if found is Kind.RELAY and powered and any(is_ground(pin.name) for pin in part.pins):
        return Kind.MODULE  # a relay board with its driver
    if found is Kind.SWITCH and {"IN", "VIN"} & {clean(pin.name) for pin in part.pins}:
        return Kind.CHIP  # a load switch
    if found is Kind.TRANSISTOR and pins == 2 and prefix in ("D", "LED"):
        return Kind.LED if prefix == "LED" else Kind.DIODE
    if found is Kind.CRYSTAL and powered:
        return Kind.CHIP  # an oscillator
    if found in (Kind.DIODE, Kind.TVS) and powered and pins > 4:
        return Kind.PROTECTION
    if (
        found is Kind.OTHER
        and prefix == "L"
        and pins > 2
        and sum(pin.kind != "no_connect" for pin in part.pins) == 2
    ):
        return Kind.INDUCTOR  # the other pins only hold it
    if found is Kind.OTHER and pins == 2 and prefix in _TWO_PIN_PREFIX:
        found = _TWO_PIN_PREFIX[prefix]
    if found is Kind.OTHER and pins == 2:
        for letter, kind in (("R", Kind.RESISTOR), ("C", Kind.CAPACITOR), ("L", Kind.INDUCTOR)):
            if prefix.startswith(letter) and parse_value(part.value, letter) is not None:
                return kind
    if found is Kind.OTHER and (pins != 2 or prefix in _ANY_PREFIX):
        text = f"{part.description} {part.keywords}".lower()
        if pins <= 12 and _GUARD.search(text) and not _NO_GUARD.search(text):
            return Kind.PROTECTION
        if "optocoupler" in text or "optoisolator" in text:
            return Kind.OPTOCOUPLER
        if ("mosfet" in text or "transistor" in text) and pins <= 8 and not powered:
            return Kind.TRANSISTOR
        if powered and _ANY_PREFIX.get(prefix) is not Kind.CONNECTOR:
            found = Kind.CHIP
        elif prefix in _ANY_PREFIX:
            found = _ANY_PREFIX[prefix]
        elif pins > 4 and any(pin.kind in ("input", "output", "power_in") for pin in part.pins):
            found = Kind.CHIP
    if found is Kind.CHIP and (
        library.startswith("Display_") or (pins <= 18 and _DISPLAY.search(f"{symbol} {part.value}"))
    ):
        return Kind.MODULE
    if (
        found in (Kind.CHIP, Kind.OTHER, Kind.CONNECTOR, Kind.SWITCH)
        and len(part.pins) > 1
        and not any(pin.number for pin in part.pins)
    ):
        return Kind.MODULE  # a block in a wiring diagram
    is_board = (
        _BOARD.search(part.footprint)
        or _BOARD_TEXT.search(part.description)
        or _BOARD_MAKER.search(f"{symbol} {part.value}")
        or _BOARD_LIBRARY.search(library)
    )
    if found is Kind.CHIP and is_board and not _RADIO_MODULE.search(symbol):
        return Kind.MODULE
    if found is Kind.INDUCTOR and re.search(
        r"@\s*\d+\s*MHz|ferrite|bead|^BLM|^MPZ|^UPZ", part.value, re.I
    ):
        return Kind.FERRITE
    return found
