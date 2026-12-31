"""Rules about USB-C, crystals and popular microcontrollers."""

from __future__ import annotations

import re
from collections.abc import Iterator

from ..circuit import Circuit
from ..finding import Problem
from ..kinds import Kind
from ..model import Net, Part, Pin
from ..names import clean
from ..values import say_ohms
from . import ERROR, INFO, WARNING, listed, rule

_CC1 = re.compile(r"CC_?1(?:_A5)?|A5(?:_CC1)?|CC1/.*")
_CC2 = re.compile(r"CC_?2(?:_B5)?|B5(?:_CC2)?|CC2/.*")


# Sockets that join two halves of a keyboard, not USB ports.
_LINK = re.compile(r"[^A-Z](?:LINK|SPLIT|RIGHT|LEFT|R|L|HALF|SIDE|INTER\w*)[^A-Z]")


@rule("usb-c-cc", "USB-C socket with wrong CC resistors", ERROR)
def usb_c_cc(circuit: Circuit) -> Iterator[Problem]:
    """A USB-C socket needs its own 5.1 kΩ resistor from each CC pin to ground.

    A charger or a computer with a USB-C port switches the 5 V on only after it has seen these
    resistors. Without them the board works with an A-to-C cable and stays dead with a C-to-C
    cable. One resistor for both CC pins fails with cables that carry a marker chip.

    The rule leaves out sockets with a chip or a jumper at the CC pins, plugs, and sockets that
    only link two halves of a keyboard.
    """
    for part in circuit.of_kind(Kind.CONNECTOR):
        cc1 = next((pin for pin in part.pins if _CC1.fullmatch(clean(pin.name))), None)
        cc2 = next((pin for pin in part.pins if _CC2.fullmatch(clean(pin.name))), None)
        if cc1 is None or cc2 is None or "PLUG" in part.symbol_name.upper():
            continue
        if _LINK.search(f" {part.ref} {part.value} ".upper()):
            continue
        power = [pin for pin in part.pins if clean(pin.name).startswith("VBUS")]
        if not power or all(circuit.is_open(pin) for pin in power):
            continue
        states = [_cc_state(circuit, pin) for pin in (cc1, cc2)]
        fix = "Connect each CC pin to ground through its own 5.1 kΩ resistor."
        if states == ["open", "open"]:
            yield Problem(
                f"The CC pins of {part.ref} are open, so a USB-C charger gives no power.",
                (part, cc1, cc2),
                fix=fix,
            )
        elif cc1.net is cc2.net and all(isinstance(state, float) for state in states):
            yield Problem(
                f"CC1 and CC2 of {part.ref} share one resistor. Cables with a marker chip then"
                " give no power.",
                (part, cc1, cc2),
                fix=fix,
            )
        else:
            for pin, state in zip((cc1, cc2), states, strict=True):
                if state == "open" and any(isinstance(other, float) for other in states):
                    yield Problem(
                        f"{pin.label} is open, so the plug works one way round only.",
                        (pin,),
                        fix=fix,
                    )
                elif state == "up":
                    yield Problem(
                        f"The 5.1 kΩ resistor of {pin.label} goes to a supply instead of ground.",
                        (pin,),
                        fix=fix,
                    )
                    break
                elif isinstance(state, float) and not 4080 <= state <= 6120:
                    yield Problem(
                        f"{pin.label} has {say_ohms(state)} to ground instead of 5.1 kΩ.",
                        (pin,),
                        fix=fix,
                    )
                    break


def _cc_state(circuit: Circuit, pin: Pin) -> str | float | None:
    """Resistance to ground, ``open``, ``up`` for a wrong pull-up, or None if it is not clear."""
    line = circuit.line(pin.net)
    pins = [p for net in line for p in circuit.pins(net) if p.part is not pin.part]
    if not pins:
        return "open"
    resistors = circuit.at(pin.net, Kind.RESISTOR)
    vbus = {id(p.net) for p in pin.part.pins if clean(p.name).startswith("VBUS")}
    if any(id(e.other(pin.net)) in vbus and not _is_rd(e.value) for e in resistors):
        return None  # a socket that delivers power, with 10 kΩ, 22 kΩ or 56 kΩ to its own supply
    parallel = [e.value for e in resistors if circuit.is_ground(e.other(pin.net))]
    if len(parallel) > 1 and all(parallel):
        return 1 / sum(1 / ohms for ohms in parallel if ohms)
    others = (Kind.CHIP, Kind.MODULE, Kind.CONNECTOR, Kind.JUMPER, Kind.SWITCH)
    if any(circuit.kind(p.part) in others for p in pins):
        return None
    pulls = circuit.pulls(pin.net)
    down = [ohms for net, ohms in pulls if circuit.is_ground(net)]
    up = [ohms for net, ohms in pulls if not circuit.is_ground(net)]
    if len(down) == 1 and not up:
        return down[0]
    return "up" if len(up) == 1 and not down and _is_rd(up[0]) else None


def _is_rd(ohms: float | None) -> bool:
    """The 5.1 kΩ with which a device shows that it wants power."""
    return ohms is not None and 4500 < ohms < 6200


# Chips whose crystal needs capacitors. Many others have them inside or work without.
_NEEDS_LOAD = re.compile(
    r"(?:^|[:_ -])(?:RP2\d{3}|STM32(?!W|U0)|GD32|AT32F|APM32|HT32|PY32|MM32F"
    r"|AT(?:MEGA|TINY|XMEGA|90|89)"
    r"|AVR(?:32|64|128)|(?:AT)?SAM(?!4L)[A-Z]\d|ESP32|ESP8266|NRF5[12]|NRF24|(?:DS)?PIC\d\d|R7FA|MSPM0"
    r"|LPC\d|MIMXRT|MCP251|MCP25[56]|MAX3421|USB2[25]\d\d|CYUSB|GL850|CH34[01]G|FT(?:2232|4232|232)H"
    r"|FT60\d|LAN8[67]|KSZ8|DP83|ENC28J|W5[15]00|W6100|CC1101|CC2500|SX127|MFRC|PN53|ST25R|VS10[05])",
    re.IGNORECASE,
)


@rule("crystal-capacitors", "Crystal without load capacitors", WARNING)
def crystal_capacitors(circuit: Circuit) -> Iterator[Problem]:
    """The crystal of a controller has no capacitor to ground at one pin or at both.

    A crystal is made for a certain load capacitance. Without it the clock runs a little too fast
    or does not start. The rule looks only at chips that are known to need the capacitors, because
    many others have them inside. Capacitors that are marked as not fitted count too.
    """
    for e in circuit.elements:
        if e.kind is not Kind.CRYSTAL or e.shorted or len({p.number for p in e.part.pins}) == 3:
            continue
        bare: list[Net] = []
        chips: list[dict[int, Pin]] = []
        for net in (e.a.net, e.b.net):
            nets = circuit.reach(net, lambda r: r.kind is Kind.RESISTOR and (r.value or 0) < 5000)
            if not any(pin.part.ref.startswith("C") for member in nets for pin in member.pins):
                bare.append(net)  # capacitors that are not fitted count: somebody thought of them
            chips.append(
                {
                    id(pin.part): pin
                    for member in nets
                    for pin in circuit.pins(member)
                    if circuit.kind(pin.part) is Kind.CHIP
                }
            )
        shared = [pin.part for key, pin in chips[0].items() if key in chips[1]]
        if not bare or not shared:
            continue
        if not any(_NEEDS_LOAD.search(t) for p in shared for t in (p.symbol_name, p.value)):
            continue
        yield Problem(
            f"{e.part.ref} has no load capacitor on {listed([net.title for net in bare])}.",
            (e.part, *bare),
            fix="Add the capacitors that the load capacitance in the crystal's datasheet asks for.",
        )


# 1.6 × 1.2 mm to 5.0 × 3.2 mm, by the size or by the short code in the name of the footprint.
_SMALL_CRYSTAL = re.compile(
    r"1\.6x1\.2|2\.0x1\.6|2\.5x2\.0|3\.2x2\.5|5\.0x3\.2|6\.0x3\.5"
    r"|(?<![\d.])(?:1612|2016|2520|3225|5032|6035)(?!\d)"
)


@rule("crystal-pins", "Crystal connected at the pins of its case", ERROR)
def crystal_pins(circuit: Circuit) -> Iterator[Problem]:
    """The clock lines go to the wrong pads of a small crystal with four pads.

    In these metal cans the quartz is between pads 1 and 3. Pads 2 and 4 are the case. If a clock
    line goes to pad 2 or 4, while pad 1 or 3 is on ground, the clock does not run.

    Source: ECX-1247, ECX-1637, ECX-2236, ECX-32, ECX-53B and ECX-64 datasheets, page 1, ECS Inc.
    """
    for part in circuit.of_kind(Kind.CRYSTAL):
        pins = {pin.number: pin for pin in part.pins}
        if pins.keys() != {"1", "2", "3", "4"} or not _SMALL_CRYSTAL.search(part.footprint):
            continue
        dead = [pin for key in "13" if circuit.is_ground((pin := pins[key]).net)]
        lost = [
            pin
            for key in "24"
            if not circuit.is_rail((pin := pins[key]).net) and not circuit.is_open(pin)
        ]
        if dead and lost:
            names = listed([pin.net.title for pin in lost])
            pads = listed([pin.number for pin in lost])
            yield Problem(
                (
                    f"{names} goes to pad {pads} of {part.ref}. That is the case:"
                    if len(lost) == 1
                    else f"{names} go to pads {pads} of {part.ref}. Those are the case:"
                )
                + " the quartz is between pads 1 and 3.",
                (part, *lost, *dead),
                fix="Connect the clock lines to pads 1 and 3, and pads 2 and 4 to ground.",
            )


# --- ESP32 ---

_FAMILY = re.compile(r"ESP32(?:-(S2|S3|C2|C3|C5|C6|H2|P4))?", re.IGNORECASE)
_GPIO = re.compile(r"(?:^|[^A-Z0-9])(?:GPIO|IO|G)_?(\d{1,2})(?!\d)")
_SENSOR = {"SENSOR_VP": 36, "SENSOR_VN": 39, "SENSOR_CAPP": 37, "SENSOR_CAPN": 38}


def _family(part: Part) -> str | None:
    """``S3`` for an ESP32-S3, an empty string for the first ESP32, None for other chips."""
    found = {
        (match[1] or "").upper()
        for text in (part.symbol_name, part.value)
        if (match := _FAMILY.search(text))
    }
    named = found - {""}
    if len(named) > 1 or not found:
        return None
    return named.pop() if named else ""


def _esp32(circuit: Circuit) -> Iterator[tuple[Part, str, dict[int, Pin]]]:
    """The ESP32 chips and modules with their family and their pins by GPIO number."""
    for part in circuit.of_kind(Kind.CHIP):
        family = _family(part)
        if family is None or len(part.pins) < 12:
            continue
        pins = {}
        for pin in part.pins:
            name = clean(pin.name)
            found = _GPIO.search(name)
            number = _SENSOR.get(name.split("/")[0]) if found is None else int(found[1])
            if number is not None:
                pins[number] = pin
        yield part, family, pins


def _level(circuit: Circuit, pin: Pin) -> str | None:
    """``high`` or ``low`` if resistors or a direct connection hold the pin there."""
    if circuit.is_open(pin) or circuit.shorted_names(pin.net):
        return None
    if circuit.is_rail(pin.net):
        return "low" if circuit.is_ground(pin.net) else "high"
    pulls = {circuit.is_ground(net) for net, ohms in _resistor_pulls(circuit, pin.net)}
    if pulls == {True}:
        return "low"
    return "high" if pulls == {False} else None


def _resistor_pulls(circuit: Circuit, net: Net) -> list[tuple[Net, float | None]]:
    """Rails behind one resistor. Unlike ``Circuit.pulls`` it does not go through switches."""
    found = []
    for e in circuit.at(net, Kind.RESISTOR):
        other = e.other(net)
        if circuit.is_rail(other) and (e.value is None or e.value < 200_000):
            found.append((other, e.value))
    return found


@rule("esp32-enable", "ESP32 without a pull-up on EN", ERROR)
def esp32_enable(circuit: Circuit) -> Iterator[Problem]:
    """The EN pin of an ESP32 is open or has no pull-up.

    The datasheets say that this pin must not float, and it has no pull-up inside. The usual
    circuit is 10 kΩ to 3.3 V and 1 µF to ground, so that the chip starts after its supply is
    stable.

    Source: ESP32 Series Datasheet, page 14, and ESP32-WROOM-32E Datasheet, pages 11 and 39,
    Espressif
    """
    for part, _, _ in _esp32(circuit):
        for pin in part.pins:
            if clean(pin.name) not in ("EN", "CHIP_PU", "CHIP_EN", "EN/CHIP_PU"):
                continue
            rails = [net for net, _ in circuit.pulls(pin.net, switches=True)]
            if circuit.is_rail(pin.net) or any(
                not circuit.is_ground(net) or circuit.shorted_names(net) for net in rails
            ):
                continue
            if any(
                circuit.kind(p.part) in (Kind.CHIP, Kind.MODULE, Kind.CONNECTOR)
                and p.kind != "open_collector"
                for net in circuit.line(pin.net)
                for p in circuit.pins(net)
                if p.part is not part
            ):
                continue
            yield Problem(
                f"{pin.label} has no pull-up, so the chip may not start.",
                (pin,),
                fix="Connect EN to 3.3 V through 10 kΩ and to ground through 1 µF.",
            )


# Family -> pin -> (level that causes trouble, what happens, severity)
_STRAPS = {
    "": {
        0: ("low", "the chip waits for a download instead of starting your program", ERROR),
        12: ("high", "the flash gets 1.8 V instead of 3.3 V and the module does not start", ERROR),
        2: ("high", "programming over the serial port fails", WARNING),
    },
    "S2": {
        0: ("low", "the chip waits for a download instead of starting your program", ERROR),
        45: ("high", "the flash gets 1.8 V instead of 3.3 V", ERROR),
        46: ("high", "programming over the serial port fails", WARNING),
    },
    "S3": {
        0: ("low", "the chip waits for a download instead of starting your program", ERROR),
        45: ("high", "the flash gets 1.8 V instead of 3.3 V", ERROR),
        46: ("high", "programming over the serial port fails", WARNING),
    },
    "C3": {
        9: ("low", "the chip waits for a download instead of starting your program", ERROR),
        8: ("low", "programming over the serial port fails", WARNING),
    },
    "C6": {
        9: ("low", "the chip waits for a download instead of starting your program", ERROR),
        8: ("low", "programming over the serial port fails", WARNING),
    },
}


@rule("esp32-strapping", "ESP32 boot pin held at the wrong level", ERROR)
def esp32_strapping(circuit: Circuit) -> Iterator[Problem]:
    """A resistor or a wire holds a boot pin of an ESP32 at the wrong level.

    The chip reads a few pins at reset to find out how to start:

    - ESP32: GPIO0 low waits for a download. GPIO12 high sets the flash to 1.8 V. GPIO2 high
      blocks the download over the serial port.
    - ESP32-S2 and S3: GPIO0 low waits for a download. GPIO45 high sets the flash to 1.8 V. GPIO46
      high blocks the download over the serial port.
    - ESP32-C3 and C6: GPIO9 low waits for a download. GPIO8 low blocks the download over the
      serial port.

    A button at one of these pins is fine, because it is open at reset.

    Source: ESP32 Series Datasheet, pages 22 to 24, and the chapter "Boot Configurations" in the
    datasheets of the other types, Espressif
    """
    for part, family, pins in _esp32(circuit):
        for number, (bad, effect, severity) in _STRAPS.get(family, {}).items():
            pin = pins.get(number)
            if pin is None or _level(circuit, pin) != bad:
                continue
            name = f"{part.symbol_name} {part.value}".upper()
            if number == 45 and family == "S3" and re.search(r"R(?:2|8|16)(?!\d)", name):
                continue  # a fuse in modules with PSRAM sets the voltage
            if number in (12, 45) and not re.search(r"WROOM|MINI", name):
                severity = WARNING  # it depends on the flash
            if number == 45 and family == "S3" and not re.search(r"N(?:4|8|16|32)(?!\d)", name):
                severity = WARNING
                effect += ". Only modules with PSRAM do not mind"
            yield Problem(
                f"{pin.label} is held {bad} at reset: {effect}.",
                (pin,),
                fix=f"Remove the pull-{'up' if bad == 'high' else 'down'} or use another pin.",
                severity=severity,
            )


@rule("esp32-input-only", "ESP32 input-only pin used as an output", ERROR)
def esp32_input_only(circuit: Circuit) -> Iterator[Problem]:
    """GPIO34 to GPIO39 of the first ESP32 cannot be outputs, and they have no pull-up resistors
    inside.

    The rule finds LEDs, transistors and inputs of other chips at these pins, and switches without
    a pull-up resistor. The newer types such as the ESP32-S3 do not have this limit.

    Source: ESP32 Series Datasheet, page 17, Espressif
    """
    for _, family, pins in _esp32(circuit):
        if family:
            continue
        buttons: list[tuple[Pin, Pin]] = []
        for number in range(34, 40):
            pin = pins.get(number)
            if pin is None or circuit.is_open(pin) or circuit.is_rail(pin.net):
                continue
            line = circuit.line(pin.net)
            others = [p for net in line for p in circuit.pins(net) if p.part is not pin.part]
            kinds = {circuit.kind(p.part) for p in others}
            if any(circuit.pulls(net) for net in line):
                continue
            if Kind.SWITCH in kinds and kinds <= {Kind.SWITCH, Kind.CAPACITOR, Kind.TEST_POINT}:
                switch = next(p for p in others if circuit.kind(p.part) is Kind.SWITCH)
                buttons.append((pin, switch))
                continue
            driven = [
                p
                for p in others
                if (circuit.kind(p.part) is Kind.TRANSISTOR and clean(p.name) in ("G", "B"))
                or circuit.kind(p.part) is Kind.LED
                or (circuit.kind(p.part) is Kind.CHIP and p.kind == "input")
            ]
            silent = (Kind.RESISTOR, Kind.CAPACITOR, Kind.TEST_POINT, Kind.TRANSISTOR, Kind.LED)
            if driven and all(circuit.kind(p.part) in silent or p in driven for p in others):
                yield Problem(
                    f"{pin.label} cannot drive {driven[0].label}: this pin is an input only.",
                    (pin, driven[0]),
                    fix="Move the signal to a pin that can be an output.",
                )
        if buttons:
            names = listed([f"pin {pin.number} ({pin.name})" for pin, _ in buttons])
            one = len(buttons) == 1
            yield Problem(
                f"{buttons[0][0].part.ref} {names} {'reads a switch' if one else 'read switches'}"
                " without a pull-up resistor. These pins have none inside.",
                tuple(pin for pair in buttons for pin in pair),
                fix="Add 10 kΩ to 3.3 V, or use another pin.",
            )


_FLASH = re.compile(r"(?:SD[0-3]|CLK|CMD|SHD|SWP|SCS|SCK|SDO|SDI)(?:/.*)?")


@rule("esp32-flash-pins", "ESP32 pin that belongs to the flash memory", ERROR)
def esp32_flash_pins(circuit: Circuit) -> Iterator[Problem]:
    """A pin of an ESP32 module is used although the memory inside the module needs it.

    These are GPIO6 to GPIO11 in the ESP32-WROOM modules. In ESP32-S3 modules with octal PSRAM,
    such as the N16R8, they are GPIO35 to GPIO37.

    Source: ESP32-WROOM-32E Datasheet, page 12, and ESP32-S3-WROOM-1 Datasheet, page 12, Espressif
    """
    for part, family, pins in _esp32(circuit):
        name = f"{part.symbol_name} {part.value}".upper()
        if family == "" and "WROOM" in name:
            taken = [pin for pin in part.pins if _FLASH.fullmatch(clean(pin.name))]
            taken += [pins[n] for n in range(6, 12) if n in pins and pins[n] not in taken]
        elif family == "S3" and "WROOM" in name and re.search(r"R(?:8|16)", part.value.upper()):
            taken = [pins[n] for n in (35, 36, 37) if n in pins]
        else:
            continue
        used = [
            pin
            for pin in taken
            if any(
                circuit.kind(p.part) not in (Kind.TEST_POINT, Kind.CONNECTOR)
                for p in circuit.pins(pin.net)
                if p.part is not part
            )
        ]
        if used:
            yield Problem(
                f"{listed([pin.label for pin in used], 3)}: the memory inside the module uses"
                f" {'this pin' if len(used) == 1 else 'these pins'}.",
                (*used,),
                fix="Move the signals to other pins.",
            )


# --- STM32 and RP2040 ---


@rule("stm32-vcap", "STM32 without a capacitor on VCAP", ERROR)
def stm32_vcap(circuit: Circuit) -> Iterator[Problem]:
    """A VCAP pin of an STM32 has no capacitor to ground.

    VCAP is the output of the regulator for the core, which needs the capacitor to be stable.
    Larger types such as the STM32F4 and STM32H7 have this pin. The STM32F411 wants 2.2 µF at each
    of two pins, or 4.7 µF if the package has only one.

    Source: STM32F411xC/xE datasheet, page 66, STMicroelectronics
    """
    for part in circuit.of_kind(Kind.CHIP):
        if not re.search(r"STM32|GD32|AT32", part.symbol_name + part.value, re.IGNORECASE):
            continue
        bare = [
            pin
            for pin in part.pins
            if clean(pin.name).startswith("VCAP") and not circuit.capacitors_to_ground([pin.net])
        ]
        if bare:
            yield Problem(
                f"{listed([pin.label for pin in bare])} {'has' if len(bare) == 1 else 'have'} no"
                " capacitor to ground.",
                tuple(bare),
                fix="Add the ceramic capacitor from the datasheet, usually 2.2 µF.",
            )


@rule("stm32-boot0", "STM32 with BOOT0 open or high", WARNING)
def stm32_boot0(circuit: Circuit) -> Iterator[Problem]:
    """BOOT0 of an STM32 is open or always high.

    The chip reads this pin at reset. If it is low, your program starts, and if it is high, the
    boot loader does. An open pin can be read as either. Connect it to ground through 10 kΩ, and
    add a button to 3.3 V if you want to use the boot loader.
    """
    for part in circuit.of_kind(Kind.CHIP):
        if not re.search(r"STM32|GD32|AT32", part.symbol_name + part.value, re.IGNORECASE):
            continue
        pin = next((pin for pin in part.pins if clean(pin.name) == "BOOT0"), None)
        if pin is None:
            continue
        others = [p for n in circuit.line(pin.net) for p in circuit.pins(n) if p.part is not part]
        if not others and not circuit.is_rail(pin.net):
            yield Problem(
                f"{pin.label} floats, so the chip may start its boot loader instead of your"
                " program.",
                (pin,),
                fix="Connect BOOT0 to ground through 10 kΩ.",
            )
        elif _level(circuit, pin) == "high" and not any(
            circuit.kind(p.part) in (Kind.SWITCH, Kind.JUMPER, Kind.CONNECTOR, Kind.CHIP)
            for p in others
        ):
            yield Problem(
                f"{pin.label} is always high, so the chip never starts your program.",
                (pin,),
                fix="Connect BOOT0 to ground through 10 kΩ.",
                severity=ERROR,
            )


@rule("stm32f103-usb", "STM32F103 without the USB pull-up", ERROR)
def stm32f103_usb(circuit: Circuit) -> Iterator[Problem]:
    """The USB socket of an STM32F103 has no 1.5 kΩ resistor from D+ to 3.3 V.

    This resistor tells the computer that a device is there. Many newer STM32 types have it
    inside, but this one does not. The same goes for the GD32F103 and the APM32F103.

    Source: STM32F103x8/xB datasheet, page 73, STMicroelectronics
    """
    for part in circuit.of_kind(Kind.CHIP):
        if not re.search(r"STM32F103|GD32F103|APM32F103", part.symbol_name + part.value, re.I):
            continue
        pin = next((p for p in part.pins if re.match(r"PA12\b", clean(p.name))), None)
        if pin is None:
            continue
        line = circuit.line(pin.net)
        plugs = [
            p
            for net in line
            for p in circuit.pins(net)
            if circuit.kind(p.part) is Kind.CONNECTOR
            and re.fullmatch(r"D\+|DP\d?|D\+\d?|USB_?D[P+]", clean(p.name))
        ]
        if plugs and not any(
            e.value is None or 1000 <= e.value <= 2700
            for net in line
            for e in circuit.at(net, Kind.RESISTOR)
        ):
            yield Problem(
                f"D+ from {pin.label} to {plugs[0].part.ref} has no 1.5 kΩ pull-up.",
                (pin, plugs[0]),
                fix="Add 1.5 kΩ from D+ to 3.3 V. This chip has no such resistor inside.",
            )


@rule("rp2040-pins", "RP2040 pin with a missing connection", WARNING)
def rp2040_pins(circuit: Circuit) -> Iterator[Problem]:
    """TESTEN of an RP2040 belongs on ground, and each USB line needs 27 Ω in series.

    Many boards work without the two resistors, so that part is an info.

    Source: RP2040 Datasheet, pages 13 and 14, Raspberry Pi
    """
    for part in circuit.of_kind(Kind.CHIP):
        if not re.search(r"RP2040", part.symbol_name + part.value) or len(part.pins) < 50:
            continue
        bare: list[tuple[Pin, Pin]] = []
        for pin in part.pins:
            name = clean(pin.name)
            if name == "TESTEN" and not circuit.is_ground(pin.net):
                yield Problem(f"{pin.label} is not on ground.", (pin,), fix="Connect it to ground.")
            elif re.fullmatch(r"USB_D[PM+-]", name):
                direct = [
                    p
                    for p in circuit.pins(pin.net)
                    if circuit.kind(p.part) in (Kind.CONNECTOR, Kind.PROTECTION)
                ]
                if direct:
                    bare.append((pin, direct[0]))
        if bare:
            names = listed([f"pin {pin.number} ({pin.name})" for pin, _ in bare])
            ends = listed(list(dict.fromkeys(end.part.ref for _, end in bare)))
            yield Problem(
                f"{part.ref} {names} {'goes' if len(bare) == 1 else 'go'} to {ends} without 27 Ω.",
                tuple(pin for pair in bare for pin in pair),
                fix="Put 27 Ω in series with each line, close to the RP2040.",
                severity=INFO,
            )
