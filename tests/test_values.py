"""Every notation here was seen on a real board."""

import pytest

from kicad_lint.values import (
    parse_rating,
    parse_value,
    parse_voltage,
    say_farads,
    say_ohms,
    say_volts,
)


@pytest.mark.parametrize(
    ("text", "ohms"),
    [
        ("10k", 10e3),
        ("100", 100),
        ("0R", 0),
        ("4k7", 4700),
        ("4K7 1%", 4700),
        ("1OK", 10e3),  # the letter O instead of a zero
        ("1OOk", 100e3),
        ("10Ohm", 10),
        ("4.7K", 4700),
        ("5,1k", 5100),
        ("2R2", 2.2),
        ("0R05", 0.05),
        ("10m", 0.01),
        ("0.5mR", 0.0005),
        ("1M", 1e6),
        ("5M1", 5.1e6),
        ("100 kΩ", 100e3),
        ("100Ω", 100),
        ("220 Ohm", 220),
        ("113 Ohm 1%", 113),
        ("22E", 22),
        ("R10K", 10e3),
        ("R0603_1K_1%_0.1W_100PPM", 1000),
        ("215k_0402_0402WGD2153TCE", 215e3),
        ("0402,1.2k", 1200),
        ("0 ohm, 1206", 0),
        ("49.9R", 49.9),
        ("76.8k0.1%25ppm", 76.8e3),
        ("10k1%", 10e3),
        ("1k2-0.1%", 1200),
        ("MF1/4W-20KΩ±1% T52", 20e3),
        ("0603WAF1002T5E", 10e3),
        ("R_Small", None),
        ("R0402", None),
        ("DNP", None),
        ("", None),
    ],
)
def test_resistors(text, ohms):
    assert parse_value(text, "R") == (None if ohms is None else pytest.approx(ohms))


@pytest.mark.parametrize(
    ("text", "farads"),
    [
        ("100n", 100e-9),
        ("100nF", 100e-9),
        ("0.1uF", 100e-9),
        (".1uF", 100e-9),
        ("0.1", 100e-9),
        ("4u7", 4.7e-6),
        ("4,7uF", 4.7e-6),
        ("4.7 µF", 4.7e-6),
        ("10UF", 10e-6),
        ("10uF/50V", 10e-6),
        ("22uF25V X7R10%", 22e-6),
        ("47uFx16V", 47e-6),
        ("100n_0402_CL05B104KB54PNC", 100e-9),
        ("CC0603_100NF_50V_10%_X7R", 100e-9),
        ("CL05B104KO5NNNC", 100e-9),
        ("CC0603KRX7R9BB104", 100e-9),
        ("220u-63V", 220e-6),
        ("12p C0G", 12e-12),
        ("4.7p C0G +/-0.1pF", 4.7e-12),
        ("104", 100e-9),
        ("1F 5.5V", 1),
        ("C_Small", None),
        ("C0402", None),
        ("TBD", None),
    ],
)
def test_capacitors(text, farads):
    assert parse_value(text, "C") == (None if farads is None else pytest.approx(farads))


@pytest.mark.parametrize(
    ("text", "henries"),
    [
        ("10uH", 10e-6),
        ("2u2", 2.2e-6),
        ("4R7", 4.7e-6),
        ("2.2uH 5.5A", 2.2e-6),
        ("22uH/830mA", 22e-6),
        ("33 nH", 33e-9),
        ("6.8uH XAL1010-682ME (Isat 21.8 A)", 6.8e-6),
        ("Ferrite bead", None),
        ("BLM18PG121SN1D", None),
    ],
)
def test_inductors(text, henries):
    assert parse_value(text, "L") == (None if henries is None else pytest.approx(henries))


@pytest.mark.parametrize(
    ("text", "volts"),
    [("10uF 6.3V", 6.3), ("10uF/25V X7R", 25), ("220u-63V", 63), ("100n", None), ("22uF25V", 25)],
)
def test_ratings(text, volts):
    assert parse_rating(text) == volts


@pytest.mark.parametrize(
    ("name", "volts"),
    [
        ("+3V3", 3.3),
        ("+3.3V", 3.3),
        ("3V3_MCU", 3.3),
        ("+3.3VA", 3.3),
        ("+3V3D", 3.3),
        ("VDD_1V35", 1.35),
        ("P3V3", 3.3),
        ("VDD3P3", 3.3),
        ("VCC1.2", 1.2),
        ("PWR5V0", 5),
        ("+5V", 5),
        ("+5VP", 5),
        ("USB5V", 5),
        ("5VIN", 5),
        ("-12V", -12),
        ("+24V_FUSED", 24),
        ("0V", 0),
        ("VCC", None),
        ("V3", None),
        ("CAN1VCC", None),
        ("IO_V3_PWM", None),
        ("9-24V", None),
        ("12V_24V_SEL", None),
        ("GPIO12", None),
        ("USB1_VIN", None),
    ],
)
def test_rail_names(name, volts):
    assert parse_voltage(name) == volts


def test_values_in_messages():
    assert [say_ohms(v) for v in (0, 0.01, 47, 4700, 1e6)] == [
        "0 Ω",
        "10 mΩ",
        "47 Ω",
        "4.7 kΩ",
        "1 MΩ",
    ]
    assert [say_farads(v) for v in (22e-12, 100e-9, 4.7e-6)] == ["22 pF", "100 nF", "4.7 µF"]
    assert say_volts(3.3) == "3.3 V"
