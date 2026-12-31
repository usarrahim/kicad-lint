"""A rule about what the pins of an STM32 can do."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from ..buses import can_line, i2c_line, spi_lines
from ..circuit import Circuit
from ..finding import Problem
from ..kinds import Kind
from ..model import Part, Pin
from ..names import clean
from . import ERROR, INFO, listed, rule

_Job = tuple[str, str]
"""A bus and one of its lines, such as I²C and SDA."""

# The functions of a pin as KiCad's symbols list them.
_FUNCTIONS = (
    ("I²C", re.compile(r"\w*I[23]C\d?_(SDA|SCL)\b")),
    ("SPI", re.compile(r"\w*SPI\d?_(MOSI|MISO|SCK)\b")),
    ("CAN", re.compile(r"(?:FD)?CAN\d?_(TX|RX)\b")),
    ("USB", re.compile(r"USB\w*_(DP|DM)\b")),
    ("SWD", re.compile(r"\w+[_-](SWDIO|SWCLK)\b")),
    ("UART", re.compile(r"US?ART(\d_[TR]X)\b")),
    # These can take the place of SPI: memory cards, quad SPI and audio.
    ("SPI?", re.compile(r"SD(?:IO|MMC\d)_(CMD|D0|CK)\b")),
    ("SPI?", re.compile(r"\w*SPI\w*_(IO[01]|CLK)\b")),
    ("SPI?", re.compile(r"(?:I2S|SAI)\d_(S?CK)")),
)
_NET_NAMES = (
    ("I²C", re.compile(r"(?<![A-Z])(SDA|SCL)(?![A-Z])")),
    ("SPI", re.compile(r"(?<![A-Z])(MOSI|MISO|SCK|SCLK)(?![A-Z])")),
    ("CAN", re.compile(r"(?<![A-Z])CAN_?\d?_?([TR]X)D?(?![A-Z])")),
    ("USB", re.compile(r"(?<![A-Z])USB_?(?:[FH]S_?)?(D[PMN+-])(?![A-Z])")),
    ("SWD", re.compile(r"(?<![A-Z])(SWDIO|SWD?CLK)(?![A-Z])")),
    ("UART", re.compile(r"(?<![A-Z])US?ART(\d_?[TR]X)D?(?![A-Z])")),
)
_SAME = {
    "SCLK": "SCK",
    "CK": "SCK",
    "CLK": "SCK",
    "CMD": "MOSI",
    "IO0": "MOSI",
    "D0": "MISO",
    "IO1": "MISO",
    "SWDCLK": "SWCLK",
    "DP": "D+",
    "DM": "D-",
    "DN": "D-",
}
# Displays call their SPI lines SDA and SCL, and some sensors call their I²C lines SDI and SCK.
_ALSO: dict[_Job, _Job] = {
    ("I²C", "SDA"): ("SPI", "MOSI"),
    ("I²C", "SCL"): ("SPI", "SCK"),
    ("SPI", "MOSI"): ("I²C", "SDA"),
    ("SPI", "SCK"): ("I²C", "SCL"),
}
# With one of these a net name is about more than one job, or about a lamp or a switch.
_OTHER_WORDS = re.compile(r"(?<![A-Z])(?:N?SS|CS|LED|EN|SEL|DET|PU|OE)(?![A-Z])")
# The serial ports of the other types can swap their pins in software.
_FIXED_UART = re.compile(r"STM32(?:F[124]|L1)", re.IGNORECASE)
# The newer SPI of these types can swap MOSI and MISO (bit IOSWP).
_FREE_SPI = re.compile(r"STM32(?:H[57]|U[35]|N6|WBA|MP)", re.IGNORECASE)


@dataclass(slots=True)
class _Use:
    """A pin of the STM32 and what the board wants from it."""

    pin: Pin
    title: str
    """The net, or the pin at the other end."""
    job: _Job
    group: str
    """The same for all lines of one bus."""
    exact: str = ""
    """The function that the net name asks for, such as I2C1_SCL."""

    @property
    def text(self) -> str:
        return f"{self.title} goes to {self.pin.label}"


@rule("stm32-pins", "STM32 pin that cannot do its job", ERROR)
def stm32_pins(circuit: Circuit) -> Iterator[Problem]:
    """A line of a bus goes to a pin of an STM32 that does not have this function.

    Every pin of an STM32 can do only certain jobs, and they differ from type to type. PB6 can be
    the clock of I2C1 on an STM32F405, for example, but not on an STM32G431. The rule looks at
    I²C, SPI, CAN, USB and the debug port. It takes the job from the net name or from the chip at
    the other end, and compares it with the functions that the symbol of the STM32 lists. The
    symbols of KiCad's own library have these lists. For other symbols the rule may stay silent.

    If all lines of an I²C or SPI bus are at pins without the function, the bus can still work in
    software. That is an info. So are MOSI and MISO swapped at a type that can swap them back, such
    as the STM32H7.

    Source: AN5543 Rev 5, page 3, STMicroelectronics.
    """
    for part in circuit.of_kind(Kind.CHIP):
        if not re.search(r"STM32", part.symbol_name + part.value, re.IGNORECASE):
            continue
        able = {pin.number: _able(pin) for pin in part.pins}
        fine: set[tuple[str, str]] = set()
        swapped: dict[tuple[str, str], list[tuple[_Use, str]]] = defaultdict(list)
        missing: dict[str, list[_Use]] = defaultdict(list)
        for pin in part.pins:
            use = _use(circuit, pin) if pin.functions and not circuit.is_open(pin) else None
            if use is None:
                continue
            bus, line = use.job
            can = able[pin.number]
            if any(use.job in able[p.number] for p in _same_line(circuit, pin)):
                fine.add((bus, use.group))
            elif (f"{bus}?", line) in can or (not use.exact and _ALSO.get(use.job) in can):
                continue
            elif others := _others(part, use.job, can):
                swapped[bus, use.group].append((use, others[0]))
            elif bus not in ("UART", "SWD"):
                missing[bus].append(use)
        for pairs in swapped.values():
            yield _swap(part, pairs)
        for bus, uses in missing.items():
            yield from _lack(bus, uses, able, part, fine)


def _able(pin: Pin) -> dict[_Job, str]:
    """The bus lines a pin can be, each with the function that does it."""
    found: dict[_Job, str] = {}
    for function in pin.functions:
        for bus, pattern in _FUNCTIONS:
            if match := pattern.match(clean(function)):
                line = _SAME.get(match[1], match[1])
                name = re.sub(r"^(?:SYS|DEBUG)_| .*", "", function)
                found.setdefault((bus, line), name)
    return found


def _same_line(circuit: Circuit, pin: Pin) -> list[Pin]:
    """All pins of the same chip on a line. One of them with the function is enough."""
    return [p for net in circuit.line(pin.net) for p in circuit.pins(net) if p.part is pin.part]


def _others(part: Part, job: _Job, can: dict[_Job, str]) -> list[str]:
    """The functions of a pin for another line of the same bus."""
    bus, line = job
    if bus == "UART" and not _FIXED_UART.search(part.symbol_name + part.value):
        return []
    return [
        function
        for (other, name), function in can.items()
        if other == bus and (bus != "UART" or name[0] == line[0])
    ]


def _use(circuit: Circuit, pin: Pin) -> _Use | None:
    """What the line at a pin is for, if its name or the other end says so."""
    if circuit.is_rail(pin.net):
        return None
    line = circuit.line(pin.net)
    named: dict[_Job, _Use] = {}
    for net in line:
        for label in sorted(net.labels):
            text = clean(label)
            for job, word in [] if _OTHER_WORDS.search(text) else _jobs(text):
                port = re.search(r"(?<![A-Z])(?:I2C|SPI|CAN)_?(\d?)", text)
                exact = f"{port[0]}_{job[1]}" if port else ""
                named.setdefault(job, _Use(pin, net.title, job, text.replace(word, "*"), exact))
    ends: dict[_Job, _Use] = {}
    for net in line:
        for other in circuit.pins(net):
            end = _end(circuit, other) if other.part is not pin.part else None
            if end:
                ends.setdefault(end, _Use(pin, other.label, end, other.part.ref))
    if len(named) != 1:  # no name, or two names that disagree
        return next(iter(ends.values())) if len(ends) == 1 else None
    use = next(iter(named.values()))
    # A net name that is wrong at the other end is the matter of another rule.
    return None if any(job[0] == use.job[0] and job != use.job for job in ends) else use


def _jobs(text: str) -> list[tuple[_Job, str]]:
    """The jobs a name speaks of, each with the word that says so."""
    found = []
    for bus, pattern in _NET_NAMES:
        for match in pattern.finditer(text):
            word = match[1]
            line = f"{word[0]}_{word[-2:]}" if bus == "UART" else _SAME.get(word, word)
            found.append(((bus, line), word))
    return found


def _end(circuit: Circuit, pin: Pin) -> _Job | None:
    """What a line is for, seen from a pin at its other end."""
    kind, name = circuit.kind(pin.part), clean(pin.name)
    if kind is Kind.CONNECTOR:
        if match := re.fullmatch(r"(D[PMN+-])\d?", name):
            return "USB", _SAME.get(match[1], match[1])
        jobs = {job for job, _ in _jobs(name)}
        return jobs.pop() if len(jobs) == 1 else None
    if kind is not Kind.CHIP:
        return None
    if line := i2c_line(pin):
        return "I²C", line
    if line := can_line(pin):
        return "CAN", line
    if line := spi_lines(pin.part).get(pin.number):
        return "SPI", line
    return None


def _swap(part: Part, pairs: list[tuple[_Use, str]]) -> Problem:
    if len(pairs) == 1:
        text = f"{pairs[0][0].text}, but this pin is {pairs[0][1]}."
    else:
        roles = listed([f"{use.pin.name} is {function}" for use, function in pairs])
        text = f"{listed([use.text for use, _ in pairs])}, but {roles}."
    is_free = _FREE_SPI.search(part.symbol_name + part.value) and all(
        use.job in (("SPI", "MOSI"), ("SPI", "MISO")) for use, _ in pairs
    )
    if is_free:
        text += " The software has to swap them back."
    return Problem(
        text,
        tuple(use.pin for use, _ in pairs),
        fix="Swap the lines at the STM32, or use other pins.",
        severity=INFO if is_free else None,
    )


def _lack(
    bus: str,
    uses: list[_Use],
    able: dict[str, dict[_Job, str]],
    part: Part,
    fine: set[tuple[str, str]],
) -> Iterator[Problem]:
    """Lines at pins that have nothing to do with the bus."""
    places = {
        use.job: [
            pin.name
            for pin in part.pins
            if use.job in able[pin.number] and re.match(r"P[A-Z]\d", pin.name)
        ]
        for use in uses
    }
    uses = [use for use in uses if places[use.job]]
    known = {function.partition(" ")[0] for pin in part.pins for function in pin.functions}
    certain = [
        use
        for use in uses
        if bus in ("CAN", "USB") or (bus, use.group) in fine or use.exact in known
    ]
    for wrong, severity in ((certain, None), ([u for u in uses if u not in certain], INFO)):
        if not wrong:
            continue
        this = "this pin has" if len(wrong) == 1 else "these pins have"
        soft = " That works only in software." if severity else ""
        yield Problem(
            f"{listed([use.text for use in wrong])}, but {this} no {bus} function.{soft}",
            tuple(use.pin for use in wrong),
            fix="Use "
            + " and ".join(
                f"{listed(places[job]).replace(' and ', ' or ')} for {job[1]}"
                for job in dict.fromkeys(use.job for use in wrong)
            )
            + ".",
            severity=severity,
        )
