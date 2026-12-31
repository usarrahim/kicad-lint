import pytest

from circuits import design
from kicad_lint.kinds import Kind, kind_of
from kicad_lint.model import Design, Net, Part, Pin


def made(ref: str, symbol: str, value: str = "", pins: str = "1 2", **more: str) -> Part:
    part = Part(ref, value or symbol.rpartition(":")[2], symbol, **more)
    for number, text in enumerate(pins.split(), 1):
        name, _, kind = text.partition(":")
        net = Net(f"net {number}")
        part.pins.append(Pin(part, str(number), name, kind or "passive", net))
    return part


@pytest.mark.parametrize(
    ("ref", "symbol", "value", "kind"),
    [
        ("R1", "Device:R", "10k", Kind.RESISTOR),
        ("R1", "mylib:0603WAF1002T5E", "10k", Kind.RESISTOR),
        ("C1", "Device:C_Polarized", "10uF", Kind.CAPACITOR),
        ("L1", "Device:L", "10uH", Kind.INDUCTOR),
        ("L1", "Device:L", "600R@100MHz", Kind.FERRITE),
        ("FB1", "mylib:BLM18PG", "BLM18PG", Kind.FERRITE),
        ("D1", "Device:LED", "red", Kind.LED),
        ("D1", "Device:D_Schottky", "SS34", Kind.DIODE),
        ("D1", "Device:D_Zener", "3V3", Kind.ZENER),
        ("D1", "Diode:SMAJ12A", "SMAJ12A", Kind.TVS),
        ("Q1", "Transistor_FET:BSS138", "BSS138", Kind.TRANSISTOR),
        ("J1", "Connector_Generic:Conn_01x02", "PWR", Kind.CONNECTOR),
        ("TP1", "Connector:TestPoint", "TP", Kind.TEST_POINT),
        ("SW1", "Switch:SW_Push", "RESET", Kind.SWITCH),
        ("Y1", "Device:Crystal", "8MHz", Kind.CRYSTAL),
        ("H1", "Mechanical:MountingHole", "M3", Kind.MECHANICAL),
        ("NT1", "Device:NetTie_2", "tie", Kind.NET_TIE),
        ("K1", "Relay:G5V-1", "G5V-1", Kind.RELAY),
        ("F1", "Device:Polyfuse", "500mA", Kind.FUSE),
        ("R1", "board-eagle-import:SparkFun-Resistors_10KOHM", "10k", Kind.RESISTOR),
        ("D1", "board-eagle-import:SparkFun-LED_LED-RED0603", "RED", Kind.LED),
        ("SJ1", "Jumper:SJ_2", "SJ", Kind.JUMPER),
    ],
)
def test_two_pin_parts(ref: str, symbol: str, value: str, kind: Kind) -> None:
    assert kind_of(made(ref, symbol, value)) is kind


CHIP = "VDD:power_in GND:power_in SDA:bidirectional SCL:input ALERT:output"


@pytest.mark.parametrize(
    ("ref", "symbol", "pins", "kind"),
    [
        ("U1", "Sensor:SHT31", CHIP, Kind.CHIP),
        ("U1", "Interface_USB:USB2514B_Bi", CHIP, Kind.CHIP),
        ("D1", "LED:WS2812B", "VDD:power_in GND:power_in DIN:input DOUT:output", Kind.CHIP),
        ("A1", "MCU_Module:Arduino_Nano", CHIP, Kind.MODULE),
        ("U1", "RF_Module:ESP32-WROOM-32", CHIP, Kind.CHIP),
        ("U1", "lib:ESP32-DevKitC", CHIP, Kind.MODULE),
        ("U1", "own:nice!nano", CHIP, Kind.MODULE),
        ("U1", "own:RP2040_Stamp", CHIP, Kind.MODULE),
        ("U1", "own:adafruit_4816_bmp390", CHIP, Kind.MODULE),
        ("U1", "own:SparkFun_TMC6300", CHIP, Kind.MODULE),
        ("U1", "board-eagle-import:SparkFun-IC-Power_TPS63070", CHIP, Kind.CHIP),
        ("DS1", "Display_Character:LCD-016N002L", CHIP, Kind.MODULE),
        ("U1", "own:VIK_module_connector", CHIP, Kind.CONNECTOR),
        ("X1", "Oscillator:SG-8002CA", CHIP, Kind.CHIP),
        ("SW1", "Power_Switch:Load_Switch", "VIN GND EN VOUT", Kind.CHIP),
        ("SW1", "Switch:SW_SPDT", "A B C", Kind.SWITCH),
        ("J1", "Connector:USB_C_Receptacle", "VBUS GND CC1 CC2", Kind.CONNECTOR),
        ("U1", "Isolator:PC817", "1 2 3 4", Kind.OPTOCOUPLER),
        ("U1", "Isolator:ISO1540", CHIP, Kind.CHIP),
        ("U1", "Power_Protection:USBLC6-2SC6", "1 2 3 4 5 6", Kind.PROTECTION),
        ("U1", "own:TPD4S009", "D1+ GND D1- D2+ VCC D2-", Kind.PROTECTION),
        ("C1", "Device:C_Feedthrough", "1 2 3", Kind.FILTER),
        ("FL1", "Device:Filter_EMI_C", "1 2 3", Kind.FILTER),
        ("U1", "own:Pi_Pico", CHIP, Kind.MODULE),
        ("U1", "own:rpi-cm4", CHIP, Kind.MODULE),
        ("U1", "own:GY-BME280", CHIP, Kind.MODULE),
        ("U1", "own:ARJM11C7-114-BA-EW2", CHIP, Kind.CONNECTOR),
        ("U1", "own:HR911105A", "TD+ TD- RD+ RD- SHIELD", Kind.CONNECTOR),
        ("U1", "own:ESP32_38PIN", " ".join(["VIN", *(f"P{n}" for n in range(29))]), Kind.MODULE),
        ("K1", "own:Relay_Board", "VCC:power_in GND:power_in IN COM NO", Kind.MODULE),
        ("L1", "own:12LRS334C", "1:input 1:output NC:no_connect NC:no_connect", Kind.INDUCTOR),
        ("U1", "own:NodeMCU_V3", CHIP, Kind.MODULE),
        ("U1", "own:MP1584", "IN+ IN- OUT+ OUT-", Kind.MODULE),
        ("U1", "own:TP4056", "IN+ IN- B+ B- OUT+ OUT-", Kind.MODULE),
        ("U1", "own:MPU6050", CHIP, Kind.MODULE),
        ("U1", "Sensor_Motion:MPU-6050", " ".join(f"P{n}" for n in range(13)), Kind.CHIP),
        ("U1", "own:DRV8825", " ".join(f"P{n}" for n in range(16)), Kind.MODULE),
        ("U1", "Driver_Motor:DRV8825PWP", " ".join(f"P{n}" for n in range(29)), Kind.CHIP),
    ],
)
def test_parts_with_more_pins(ref: str, symbol: str, pins: str, kind: Kind) -> None:
    assert kind_of(made(ref, symbol, pins=pins)) is kind


def test_uses_the_description_of_unknown_symbols() -> None:
    part = made("D5", "lib:XYZ123", pins="1 2 3 4", description="ESD protection diode array")
    assert kind_of(part) is Kind.PROTECTION


def test_a_board_on_pin_headers_is_a_module() -> None:
    part = made("U3", "lib:MY_THING", pins=CHIP, footprint="Module:Breakout_2x8")
    assert kind_of(part) is Kind.MODULE


def test_a_block_without_pin_numbers_is_a_module() -> None:
    part = made("U3", "lib:MY_THING", pins=CHIP)
    part.pins[:] = [Pin(part, "", pin.name, pin.kind, pin.net) for pin in part.pins]
    assert kind_of(part) is Kind.MODULE


def test_helper_builds_the_expected_kinds() -> None:
    text = "R1 1k A B\nC1 1uF A B\nLED1 red A B\nNT1 tie A B\nSW1 on A B\nU1 X VDD=A GND=B"
    parts = design(text).parts
    assert isinstance(design(text), Design)
    assert [kind_of(part) for part in parts] == [
        Kind.RESISTOR,
        Kind.CAPACITOR,
        Kind.LED,
        Kind.NET_TIE,
        Kind.SWITCH,
        Kind.CHIP,
    ]
