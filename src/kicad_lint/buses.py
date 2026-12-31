"""Which line of a bus a pin is, told by the names of the pins."""

from __future__ import annotations

import re

from .model import Part, Pin
from .names import clean

SDA = re.compile(r"(?:I2C|IIC|TWI|SMB|M|S)?\d?_?SDA_?[A-Z]?\d?|SMB_?DATA?")
SCL = re.compile(r"(?:I2C|IIC|TWI|SMB|M|S)?\d?_?SCL_?[A-JL-Z]?\d?|SMB_?CLK")

_SPI_OUTPUT = re.compile(r"(?:MISO|S?DO|SO|S?DOUT)(?:[/_( ].*)?")
_SPI_INPUT = re.compile(r"(?:MOSI|S?DI|SI|S?DIN)(?:[/_( ].*)?")
_SPI_CLOCK = re.compile(r"(?:SPI_?)?(?:SCK|SCLK|CLK|SPC|SPCK|SCL)(?:[/_( ].*)?")
_SPI_SELECT = re.compile(r"/?N?_?(?:CS|SS|CE|SCS|SSEL|LOAD|SYNC)(?:B|N|_N)?(?:[/_( ].*)?")
# These lead the bus, so their data output is MOSI.
_USB_BRIDGE = re.compile(r"CH34|FT\d|CP21|MCP22")

_CAN_HIGH = re.compile(r"CAN_?H\d?")
_CAN_DATA = re.compile(r"(?:CAN_?)?([TR]X)D?")


def i2c_line(pin: Pin) -> str | None:
    """``SDA``, ``SCL`` or None."""
    name = clean(pin.name)
    return "SDA" if SDA.fullmatch(name) else "SCL" if SCL.fullmatch(name) else None


def spi_lines(part: Part) -> dict[str, str]:
    """Pin number to ``MOSI``, ``MISO`` or ``SCK`` for a chip that is controlled over SPI."""
    if _USB_BRIDGE.match(clean(part.value)):
        return {}
    found, selected = {}, False
    for pin in part.pins:
        name = clean(pin.name)
        output, data = bool(_SPI_OUTPUT.fullmatch(name)), bool(_SPI_INPUT.fullmatch(name))
        if output != data:
            found[pin.number] = "MISO" if output else "MOSI"
        elif not output and _SPI_CLOCK.fullmatch(name):
            found[pin.number] = "SCK"
        selected = selected or _SPI_SELECT.fullmatch(name) is not None
    lines = {*found.values()}
    return found if selected and "SCK" in lines and len(lines) > 1 else {}


def can_line(pin: Pin) -> str | None:
    """``TX`` or ``RX`` for a pin of a CAN transceiver, named from the side of the controller."""
    data = _CAN_DATA.fullmatch(clean(pin.name))
    if data and any(_CAN_HIGH.fullmatch(clean(other.name)) for other in pin.part.pins):
        return data[1]
    return None
