"""Rules about buses and single signals."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from ..buses import SCL, SDA, i2c_line, spi_lines
from ..circuit import Circuit, Element
from ..finding import Problem
from ..kinds import Kind
from ..model import Net, Part, Pin
from ..names import clean
from ..parts import part_numbers
from . import ERROR, INFO, WARNING, listed, rule

_SELECT = re.compile(r"N?_?CS_?[NB]?|SS|NSS|CSX|SCS|SPI_CS|CE|D/?C|DCX|RS|D/CX|A0/DC|SCE")
# Level shifters, buffers, USB bridges and receivers with pull-ups inside.
_OWN_PULL_UP = re.compile(
    r"[TLN]XS010\d|TCA9406|TCA980\d|NTS010\d|TPD12S01[56]|CH341"
    r"|(?:MAX|SAM|NEO|ZED|CAM)-?[A-Z]?(?:8|9|10)\w?"
)
# The second port of a sensor, for another sensor. It has its own pull-ups.
_SENSOR_PORT = re.compile(r"SDA_C|SCL_C|ASDA|ASCL|AUX_?(?:SDA|SCL|DA|CL)")
# GPIO2 and GPIO3 of a Raspberry Pi have 1.8 kΩ to 3.3 V on the board.
# Source: Raspberry Pi Compute Module 4 datasheet, page 8
_PI = re.compile(r"(?:raspberry.?pi|^rpi)(?!.?pico)|^cm[345]|compute.?module", re.IGNORECASE)
_PI_LINE = re.compile(r"(?:.*/)?(?:(?:GPIO|BCM)_?0?[23](?!\d)|SDA1?|SCL1?)(?:\W.*)?")
_LABEL_SDA = re.compile(r"(?:.*[^A-Z])?(?:SDA|SMBDAT|SMBDATA)(?:[^A-Z].*)?")
_LABEL_SCL = re.compile(r"(?:.*[^A-Z])?(?:SCL|SMBCLK)(?:[^A-Z].*)?")


def _on_i2c(circuit: Circuit, part: Part) -> bool:
    """False for chips that use their SDA and SCL pins for SPI."""
    selects = [pin for pin in part.pins if _SELECT.fullmatch(clean(pin.name))]
    return all(circuit.is_open(pin) or circuit.is_supply(pin.net) for pin in selects)


def _lines(circuit: Circuit, role: re.Pattern[str]) -> list[list[Net]]:
    """The signal lines that touch a chip pin with a matching name."""
    seen: set[int] = set()
    found = []
    for net in circuit.design.nets:
        if id(net) in seen or circuit.is_rail(net):
            continue
        if any(
            role.fullmatch(clean(pin.name))
            and circuit.kind(pin.part) is Kind.CHIP
            and _on_i2c(circuit, pin.part)
            for pin in circuit.pins(net)
        ):
            line = circuit.line(net)
            seen.update(id(member) for member in line)
            found.append(line)
    return found


def _is_pi_line(pin: Pin) -> bool:
    names = f"{pin.part.symbol_name}\n{pin.part.value}"
    return any(map(_PI.search, names.split("\n"))) and bool(_PI_LINE.fullmatch(clean(pin.name)))


def _pulled_together(circuit: Circuit) -> set[int]:
    """Nets with a resistor to a net where a resistor of the other I²C line ends as well.

    That is a pull-up, also if nothing tells that the common net is a supply. It can be a pin of
    the controller that switches the pull-ups.
    """
    ends: dict[str, dict[int, set[int]]] = {"SDA": defaultdict(set), "SCL": defaultdict(set)}
    for net in circuit.design.nets:
        for role in {i2c_line(pin) for pin in circuit.pins(net)} - {None}:
            for e in circuit.at(net, Kind.RESISTOR):
                if e.value is None or e.value >= 500:
                    ends[role or ""][id(e.other(net))].add(id(net))
    both = ends["SDA"].keys() & ends["SCL"].keys()
    return {net for end in both for side in ends.values() for net in side[end]}


@rule("i2c-pull-up", "I²C line without a pull-up resistor", WARNING)
def i2c_pull_up(circuit: Circuit) -> Iterator[Problem]:
    """SDA or SCL connects two chips, but no resistor pulls it up.

    The chips on an I²C bus can only pull the lines low. A resistor to the supply has to bring
    them back up, or the bus does not work. If a connector is on the bus, the resistors may sit on
    another board, and the finding is only an info. Modules usually bring their own resistors, so
    a bus with a module is left out.

    How to choose the resistors: I2C Bus Pullup Resistor Calculation, Texas Instruments,
    https://www.ti.com/lit/pdf/slva689
    """
    missing: dict[tuple[str, ...], list[tuple[Net, list[Pin]]]] = defaultdict(list)
    pulled = _pulled_together(circuit)
    for role in (SDA, SCL):
        for line in _lines(circuit, role):
            if any(id(net) in pulled for net in line):
                continue
            pins = [pin for net in line for pin in circuit.pins(net)]
            kinds = {circuit.kind(pin.part) for pin in pins}
            chips = {id(p.part): p for p in pins if circuit.kind(p.part) is Kind.CHIP}
            if len(chips) < 2 or Kind.MODULE in kinds or any(map(_is_pi_line, pins)):
                continue
            if any(_OWN_PULL_UP.match(clean(pin.part.value)) for pin in chips.values()):
                continue
            if any(_SENSOR_PORT.fullmatch(clean(pin.name)) for pin in chips.values()):
                continue
            if any(circuit.pulls(net) for net in line):
                continue
            if any(circuit.is_supply(e.other(n)) for n in line for e in circuit.at(n, Kind.LED)):
                continue
            key = tuple(sorted(pin.part.ref for pin in chips.values()))
            net = next((n for n in line if n.labels), line[0])
            missing[key].append((net, list(chips.values())))
    for refs, lines in missing.items():
        nets = [net for net, _ in lines]
        names = listed(list(dict.fromkeys(net.title for net in nets)))
        outside = len(nets) == 1 or any(
            circuit.kind(pin.part) in (Kind.CONNECTOR, Kind.TEST_POINT)
            for net in nets
            for member in circuit.line(net)
            for pin in circuit.pins(member)
        )
        yield Problem(
            f"{names} between {listed(refs)} {'has' if len(nets) == 1 else 'have'} no pull-up"
            + (" on this board." if outside else "."),
            (*nets, *lines[0][1]),
            fix="Add one resistor per line to the supply of the bus, 2.2 kΩ to 10 kΩ.",
            severity=INFO if outside else None,
        )


# Many microcontrollers name the pin and its function: GPIO20/USB_D+, PA12/USB_DP or P3.6/UDP.
_BEFORE = (
    r"(?:.*/|(?:P[A-K]|GPIO|IO)\d+[-_ ]+)?"
    r"(?:(?:USB|U|HS|FS|OTG|P\d|DN\d|D\d|UD|UP|USBH|USBD)?[-_]?\d?_?){1,3}"
)
_AFTER = r"(?:_?\d|_?DN\d|_?UP)?(?:[/ (].*)?"
_PLUS = re.compile(rf"{_BEFORE}(?:D_?\+|D_?P){_AFTER}|D\+.*")
_MINUS = re.compile(rf"{_BEFORE}(?:D_?-|D_?[MN]){_AFTER}|D-.*")
_PAIRS = (
    ("SDA", "SCL", SDA, SCL),
    ("D+", "D-", _PLUS, _MINUS),
    ("CANH", "CANL", re.compile(r"CAN_?H\d?"), re.compile(r"CAN_?L\d?")),
    ("MOSI", "MISO", re.compile(r"(?:SPI\d?_)?MOSI\d?"), re.compile(r"(?:SPI\d?_)?MISO\d?")),
)


def _is_unique(pin: Pin) -> bool:
    """False if a mistake in the symbol gave both lines of a pair the same name."""
    return all(other.net is pin.net or other.name != pin.name for other in pin.part.pins)


def _is_small(element: Element) -> bool:
    """A series resistor in a data line."""
    return element.kind is Kind.RESISTOR and element.value is not None and element.value <= 47


@rule("swapped-lines", "Two lines of a bus are swapped or joined", ERROR)
def swapped_lines(circuit: Circuit) -> Iterator[Problem]:
    """Two lines that belong apart are on one net: SDA and SCL, D+ and D-, CANH and CANL, or MOSI
    and MISO.

    The names of the pins decide, not the names of the nets. A chip that joins its own D+ and D-
    is left out, because charging ports do that on purpose.

    A USB-C socket has each line twice, D+ at A6 and B6, and D- at A7 and B7. The two rows face
    each other the other way round, so it is easy to join A6 with B7. The port then works only
    with the plug one way round.
    """
    for part in circuit.of_kind(Kind.CONNECTOR):
        yield from _crossed_rows(part)
    for one, two, first, second in _PAIRS:
        both = {
            id(part)
            for part in circuit.parts
            if circuit.kind(part) in (Kind.CHIP, Kind.MODULE, Kind.CONNECTOR)
            and not _MUX.search(f"{part.symbol_name} {part.value}".upper())
            and any(first.fullmatch(clean(pin.name)) for pin in part.pins)
            and any(second.fullmatch(clean(pin.name)) for pin in part.pins)
        }
        seen: set[int] = set()
        found: dict[frozenset[str], list[tuple[Pin, Pin]]] = {}
        for net in circuit.design.nets:
            if id(net) in seen or circuit.is_rail(net):
                continue
            pins = [pin for pin in circuit.pins(net) if id(pin.part) in both]
            if not any(first.fullmatch(clean(pin.name)) for pin in pins):
                continue
            line = circuit.reach(net, _is_small)
            seen.update(id(member) for member in line)
            pins = [pin for member in line for pin in circuit.pins(member) if id(pin.part) in both]
            a = [pin for pin in pins if first.fullmatch(clean(pin.name))]
            b = [pin for pin in pins if second.fullmatch(clean(pin.name))]
            pairs = [
                (x, y)
                for x in a
                for y in b
                if x.part is not y.part and _is_unique(x) and _is_unique(y)
            ]
            if one == "SDA" and a and b:
                pairs.append((a[0], b[0]))
            joined = {id(pin.part) for pin in a} & {id(pin.part) for pin in b}
            if not pairs or (joined and one != "SDA"):
                continue  # charging ports have D+ and D- joined on purpose
            x, y = pairs[0]
            found.setdefault(frozenset((x.part.ref, y.part.ref)), []).append((x, y))
        for refs, crossed in found.items():
            x, y = crossed[0]
            if len(crossed) > 1 and len(refs) == 2:
                text = f"{one} and {two} are swapped between {listed(sorted(refs))}."
            else:
                text = f"{x.label} and {y.label} are on the same line {x.net.title}."
            yield Problem(
                text,
                tuple(pin for pair in crossed for pin in pair),
                fix=f"Connect {one} to {one} and {two} to {two}.",
            )


def _crossed_rows(part: Part) -> Iterator[Problem]:
    pins = {pin.number: pin for pin in part.pins if pin.number in ("A6", "A7", "B6", "B7")}
    if len(pins) < 4 or not (
        _PLUS.fullmatch(clean(pins["A6"].name)) and _MINUS.fullmatch(clean(pins["A7"].name))
    ):
        return
    if (
        pins["A6"].net is pins["B7"].net
        and pins["A7"].net is pins["B6"].net
        and pins["A6"].net is not pins["A7"].net
    ):
        yield Problem(
            f"A6 of {part.ref} is joined with B7, and A7 with B6. The port works only with the"
            " plug one way round.",
            tuple(pins.values()),
            fix="Join A6 with B6 (D+) and A7 with B7 (D-).",
        )


_LABEL_MOSI = re.compile(r"(?:.*[^A-Z])?(?:MOSI|COPI)(?:[^A-Z].*)?")
_LABEL_MISO = re.compile(r"(?:.*[^A-Z])?(?:MISO|CIPO)(?:[^A-Z].*)?")


@rule("swapped-label", "Net name and pin name disagree", ERROR)
def swapped_label(circuit: Circuit) -> Iterator[Problem]:
    """A net is called SDA, but it goes to the SCL pin of a chip, or the other way round. The same
    for MOSI and MISO at the data pins of an SPI chip: MOSI is the line into the chip, so it goes
    to DI, SDI or SI, and MISO to DO, SDO or SO.

    If all chips of the bus are swapped in the same way, the board works, and only the label is
    wrong.
    """
    found: dict[str, list[tuple[str, Pin, str]]] = defaultdict(list)
    for net in circuit.design.nets:
        named = {
            role
            for label in net.labels
            for role, pattern in (("SDA", _LABEL_SDA), ("SCL", _LABEL_SCL))
            if pattern.fullmatch(clean(label))
        }
        if len(named) != 1 or circuit.is_rail(net):
            continue
        label = named.pop()
        roles = {
            role: pin
            for pin in circuit.pins(net)
            if circuit.kind(pin.part) is Kind.CHIP and (role := i2c_line(pin))
        }
        if len(roles) == 1 and label not in roles:
            role, pin = next(iter(roles.items()))
            found[pin.part.ref].append((net.title, pin, f"{role} pin"))
    for part in circuit.of_kind(Kind.CHIP, Kind.MODULE):
        if crossed := list(_crossed_data(circuit, part)):
            found[part.ref] += crossed
    for pairs in found.values():
        texts = list(dict.fromkeys(f"{title} goes to {pin.label}" for title, pin, _ in pairs))
        yield Problem(
            f"{listed(texts)}" + (f", which is the {pairs[0][2]}." if len(texts) == 1 else "."),
            tuple(pin for _, pin, _ in pairs),
            fix="Swap the two lines at the chip, or fix the label.",
        )


def _crossed_data(circuit: Circuit, part: Part) -> Iterator[tuple[str, Pin, str]]:
    """Data pins of an SPI chip on a line that is named after the other direction."""
    roles = spi_lines(part)
    for pin in part.pins:
        role = roles.get(pin.number)
        if role not in ("MOSI", "MISO") or circuit.is_open(pin):
            continue
        titles = {
            line: net.title
            for net in circuit.line(pin.net)
            for label in net.labels
            for line, pattern in (("MOSI", _LABEL_MOSI), ("MISO", _LABEL_MISO))
            if pattern.fullmatch(clean(label))
        }
        if len(titles) == 1 and role not in titles:
            (title,) = titles.values()
            yield title, pin, "data output" if role == "MISO" else "data input"


_ADDRESS = re.compile(
    r"A[0-2]|AD[0-2]|ADDR?_?\d?|ADR_?\d?|AS|A?SEL|SA_?[01]|ADD_?SEL|I2C_?ADDR?\d?"
    r"|(?:SDO|AD0|SA0|ADO|MISO)(?:/(?:SDO|AD0|SA0|ADO|ADDR|DO|A0))?"
)
_MUX = re.compile(r"TS3USB|TS5USB|FSUSB|PI3USB|SGM72|BL15\d\d|HD3SS|CH44\d|NX3DV|STMUX|TMUX|PI5USB")
_WAKE = re.compile(
    r"XSHUT|XSHDN|SHDN|SHUTDOWN|EN|ENABLE|CE|RESET|RST|NRST|PWDN|PDN|SLEEP|LPN|INT/ADDR"
)


@rule("i2c-address", "Two equal chips with the same I²C address", ERROR)
def i2c_address(circuit: Circuit) -> Iterator[Problem]:
    """Two chips of the same type share an I²C bus, and their address pins are connected alike.

    Both then answer to the same address. Chips that the controller can wake one by one, for
    example through XSHUT, are left out, because the program can give them different addresses.
    Two chips without any address pin are a warning, because some types take a new address from
    the program.
    """
    buses: dict[tuple[str, int, int], list[Part]] = defaultdict(list)
    nets = {}
    for part in circuit.of_kind(Kind.CHIP):
        data = [pin for pin in part.pins if i2c_line(pin) == "SDA" and not circuit.is_open(pin)]
        clock = [pin for pin in part.pins if i2c_line(pin) == "SCL" and not circuit.is_open(pin)]
        if len(data) != 1 or len(clock) != 1 or len(part.pins) > 40:
            continue
        name = clean(part.value if part.value not in ("", "~") else part.symbol_name)
        key = (name, id(data[0].net), id(clock[0].net))
        buses[key].append(part)
        nets[key] = data[0].net
    for key, parts in buses.items():
        settings: dict[tuple[object, ...], list[Part]] = defaultdict(list)
        for part in parts:
            settings[_address(circuit, part)].append(part)
        for setting, same in settings.items():
            if len(same) < 2:
                continue
            wakes = [
                {id(pin.net) for pin in part.pins if _WAKE.fullmatch(clean(pin.name))}
                for part in same
            ]
            if any(wakes) and len({frozenset(wake) for wake in wakes}) == len(same):
                continue  # the controller can wake them one by one
            who = listed([part.ref for part in same])
            yield Problem(
                f"{who} ({same[0].value}) are on the same I²C bus"
                + (" with the same address pins." if setting else " and have no address pins."),
                (*same, nets[key]),
                fix="Set different addresses, use a second bus, or add an I²C multiplexer.",
                severity=ERROR if setting else WARNING,
            )


def _address(circuit: Circuit, part: Part) -> tuple[object, ...]:
    """What the address pins of a part are connected to."""
    found = []
    bus = {id(pin.net): role for pin in part.pins if (role := i2c_line(pin))}
    for pin in sorted(part.pins, key=lambda pin: pin.number):
        if not _ADDRESS.fullmatch(clean(pin.name)):
            continue
        rails = circuit.pulls(pin.net, switches=True)
        if circuit.is_open(pin):
            level: object = "open"
        elif id(pin.net) in bus:
            level = bus[id(pin.net)]
        elif circuit.is_rail(pin.net):
            level = "low" if circuit.is_ground(pin.net) else "high"
        elif len(rails) == 1:
            level = "low" if circuit.is_ground(rails[0][0]) else "high"
        else:
            level = id(pin.net)
        found.append((clean(pin.name), level))
    return tuple(found)


_TXD = re.compile(r"(?:U?S?ART\d?_?|U\d_?|LPUART\d?_?|UART_?)?TXD?\d?(?:_?OUT)?")
_RXD = re.compile(r"(?:U?S?ART\d?_?|U\d_?|LPUART\d?_?|UART_?)?RXD?\d?(?:_?IN)?")


def _uart_role(pin: Pin) -> str | None:
    """Only for pins that do nothing else: ``TXD`` or ``TXD0/GPIO1``, but not ``PA9/USART1_TX``."""
    first = clean(pin.name).split("/")[0]
    return "TX" if _TXD.fullmatch(first) else "RX" if _RXD.fullmatch(first) else None


@rule("swapped-uart", "Two serial outputs connected together", ERROR)
def swapped_uart(circuit: Circuit) -> Iterator[Problem]:
    """The TXD pins of two chips are on one line, and no RXD pin is.

    Two outputs then work against each other, and neither chip hears the other one. TXD of one
    side belongs on RXD of the other. Transceivers for CAN or RS-485 are left out, because they
    name the pin after the signal of the controller.
    """
    seen: set[int] = set()
    for net in circuit.design.nets:
        if id(net) in seen or circuit.is_rail(net):
            continue
        if not any(_uart_role(pin) == "TX" for pin in circuit.pins(net)):
            continue
        line = circuit.line(net)
        seen.update(id(member) for member in line)
        pins = [
            pin
            for member in line
            for pin in circuit.pins(member)
            if circuit.kind(pin.part) is Kind.CHIP
        ]
        senders = {id(pin.part): pin for pin in pins if _uart_role(pin) == "TX"}
        if len(senders) < 2 or any(_uart_role(pin) == "RX" for pin in pins):
            continue
        if any(_is_transceiver(pin.part) for pin in senders.values()):
            continue  # these name the pin after the signal of the controller
        one, two, *_ = senders.values()
        yield Problem(
            f"{one.label} and {two.label} are both outputs, on {net.title}.",
            (one, two),
            fix="Cross the lines: TXD of one chip goes to RXD of the other.",
        )


# The bus side of transceivers for CAN, LIN, K-line, RS-485 and RS-232, and of network chips.
_BUS_PIN = re.compile(r"CAN_?[HL]\d?|LIN|K|WAKE|SPLIT|N?RE|DE|T\d?OUT|R\d?IN|MDIO|TXEN|TX_?EN")


def _is_transceiver(part: Part) -> bool:
    return bool(re.search(r"CAN|LIN|ISO|MUX|SWITCH", _about(part))) or any(
        _BUS_PIN.fullmatch(clean(pin.name)) for pin in part.pins
    )


def _about(part: Part) -> str:
    return f"{part.symbol} {part.value} {part.description} {part.keywords}".upper()


def _is_borrowed(part: Part) -> bool:
    """Whether the value names another part than the symbol. Its pin types say nothing then."""
    value, symbol = (
        re.sub(r"74[A-Z]+(?=\d)", "74", clean(name)) for name in (part.value, part.symbol_name)
    )
    number = re.match(r"[A-Z]{0,4}(\d{2,})", value)
    return (
        number is not None
        and re.match(r"[A-Z]{0,4}\d{3,}", symbol) is not None
        and number[1] not in symbol
    )


# Inputs that usually have a pull-up inside.
_OWN_LEVEL = re.compile(r"N?OCS?|N?OVC|NRST|MCLR|N?RESET|RST|MR")


@rule("open-drain", "Open-drain output without a pull-up", WARNING)
def open_drain(circuit: Circuit) -> Iterator[Problem]:
    """An output that can only pull low drives an input, and nothing pulls the line up.

    The input then never gets a clear high level. The type of the pin in the symbol tells whether
    an output is open drain. Lines to a general-purpose pin of a controller are left out, because
    the program can turn on a pull-up there.
    """
    for part in circuit.of_kind(Kind.CHIP):
        if _is_borrowed(part):
            continue
        loose: dict[int, tuple[Pin, Pin]] = {}
        for pin in part.pins:
            if pin.kind != "open_collector" or circuit.is_open(pin) or circuit.is_rail(pin.net):
                continue
            line = circuit.line(pin.net)
            others = [p for net in line for p in circuit.pins(net) if p.part is not part]
            kinds = {circuit.kind(p.part) for p in others}
            readers = [
                p
                for p in others
                if circuit.kind(p.part) is Kind.CHIP
                and p.kind in ("input", "bidirectional", "tri_state")
            ]
            if not readers or kinds - {Kind.CHIP, Kind.CAPACITOR, Kind.TEST_POINT, Kind.RESISTOR}:
                continue
            if any(circuit.pulls(net) for net in line):
                continue
            if any(p.kind != "input" or _OWN_LEVEL.match(clean(p.name)) for p in readers):
                continue  # most controllers have pull-ups that the program can turn on
            loose.setdefault(id(pin.net), (pin, readers[0]))
        if loose:
            pins = [pin for pin, _ in loose.values()]
            names = listed([f"pin {pin.number} ({pin.name})" for pin in pins])
            nets = listed([pin.net.title for pin in pins])
            yield Problem(
                f"{part.ref} {names} can only pull low, and nothing pulls {nets} up.",
                tuple(end for ends in loose.values() for end in ends),
                fix="Add a pull-up resistor of about 10 kΩ"
                + (" to each line." if len(pins) > 1 else "."),
            )


@rule("divider-voltage", "Divider gives more than the chip can take", ERROR)
def divider_voltage(circuit: Circuit) -> Iterator[Problem]:
    """A voltage divider in front of a controller gives more than the supply of that chip.

    Most inputs do not take more than the supply voltage. The rule needs the values of both
    resistors and rails with a known voltage. It looks at microcontrollers and analog-to-digital
    converters.

    An example from a forum, where 20 kΩ and 10 kΩ make 5 V from 15 V for an ESP32:
    https://forum.arduino.cc/t/reading-12-volt-battery-using-an-esp32/990657
    """
    for net in circuit.design.nets:
        if circuit.is_rail(net):
            continue
        resistors = circuit.at(net, Kind.RESISTOR)
        if len(resistors) != 2 or any(not e.value for e in resistors):
            continue
        ends = [(circuit.voltage(e.other(net)), e) for e in resistors]
        low = [e for volts, e in ends if volts == 0]
        high = [(volts, e) for volts, e in ends if volts]
        if len(low) != 1 or len(high) != 1:
            continue
        volts, top = high[0]
        r_top, r_low = top.value or 0, low[0].value or 0
        middle = volts * r_low / (r_top + r_low)
        for pin in circuit.pins(net):
            part = pin.part
            if circuit.kind(part) is not Kind.CHIP or not _READS.search(_about(part)):
                continue
            supplies = [circuit.voltage(p.net) for p in circuit.supply_pins(part)]
            known = [v for v in supplies if v]
            if not known or len(known) != len(supplies) or middle <= 1.1 * max(known):
                continue
            yield Problem(
                f"{pin.label} gets {middle:.3g} V from the divider on {net.title}, but the chip"
                f" runs on {max(known):g} V.",
                (pin, top.part, low[0].part),
                fix=f"Make {top.part.ref} larger or {low[0].part.ref} smaller.",
            )
            break


# Chips whose inputs must stay below their supply.
_READS = re.compile(
    r"MCU_|MICROCONTROLLER|STM32|ESP32|ESP8266|RP2\d{3}|NRF5|ATSAM|ATMEGA|ATTINY|ANALOG_ADC|PIC1|CH32"
)


# Logic families with CMOS inputs. TTL inputs (74LS, 74S, 74F) read high when they are open.
_CMOS = re.compile(
    r"(?:SN|CD|MC|MM|TC|NL[VX]?|U|M)?74(?:HC[TSU]?|HCTS|AHC[TU]?|AHCT1G|AC[TQ]?|FCT|LCX|LV[CXT]?|LVC[HZ]?"
    r"|LVT|ALVC|AUP|AUC|VHC[TU]?|VCX)(?:[123]G)?[TU]?\d|(?:CD|HEF|HCF|MC1|TC)4[05]\d\d"
)
# Pins that a symbol calls inputs although they are none: NC, outputs such as 3Y or Q2, and the
# clock output of a CD4060.
_NO_INPUT = re.compile(r"N\.?C\.?|\(PHI\)O|PHI_?O|.*OUT|\d?[YQ]\d?")
_AMPLIFIER = re.compile(r"op.?amp|operational|comparator", re.IGNORECASE)
_AMPLIFIER_INPUT = re.compile(r"[+-]|(?:\d|[A-D])?_?IN_?(?:\d|[A-D])?_?[+-]|[+-]_?IN_?[A-D1-4]?")


@rule("floating-input", "Input left open", WARNING)
def floating_input(circuit: Circuit) -> Iterator[Problem]:
    """An input of a logic chip is open. It picks up noise, and the output switches at random.

    An open input can also stay between low and high. Both transistors behind it then conduct, and
    the chip gets warm. The rule covers CMOS logic such as the 74HC and CD4000 families. An open
    input of an op-amp is an info. TTL chips such as the 74LS family are left out, because they
    read an open input as high.

    Read more: Implications of Slow or Floating CMOS Inputs, Texas Instruments,
    https://www.ti.com/lit/pdf/scba004
    """
    for part in circuit.of_kind(Kind.CHIP):
        open_pins = [
            pin
            for pin in part.pins
            if pin.kind == "input"
            and circuit.is_open(pin)
            and not _NO_INPUT.fullmatch(clean(pin.name))
        ]
        if not open_pins or not circuit.supply_pins(part):
            continue
        names = [clean(name) for name in part_numbers(part)]
        if any(_CMOS.match(name) for name in names):
            why, severity = "CMOS inputs must not be left open.", WARNING
        elif _AMPLIFIER.search(f"{part.symbol} {part.description} {part.keywords}"):
            open_pins = [p for p in open_pins if _AMPLIFIER_INPUT.fullmatch(p.name.strip())]
            why, severity = "An amplifier with open inputs can oscillate.", INFO
        else:
            continue
        if open_pins:
            pins = listed([f"{p.number} ({p.name})" if p.name else p.number for p in open_pins])
            yield Problem(
                f"{part.ref} ({part.value}): nothing is connected to the "
                f"{'input' if len(open_pins) == 1 else 'inputs'} {pins}. {why}",
                tuple(open_pins),
                fix="Connect unused logic inputs to ground or to the supply. Connect the output "
                "of an unused op-amp to its negative input and put the other input on a fixed "
                "voltage.",
                severity=severity,
            )
