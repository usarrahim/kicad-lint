import pytest

from kicad_lint.names import (
    is_ground,
    is_main_supply_pin,
    is_negative,
    is_pad,
    is_supply,
    is_supply_pin,
    rail_voltage,
)


@pytest.mark.parametrize(
    "name", ["GND", "AGND", "GNDA", "GND_1", "PGND", "VSS", "VSSA", "0V", "0", "GND/EP", "~{GND}"]
)
def test_grounds(name: str) -> None:
    assert is_ground(name)
    assert not is_supply(name)


@pytest.mark.parametrize("name", ["GND_SENSE", "GND_EN", "VCC", "", "RESET", "PE", "QGND"])
def test_not_grounds(name: str) -> None:
    assert not is_ground(name)


@pytest.mark.parametrize(
    "name",
    [
        "+3V3",
        "+3.3V",
        "VCC",
        "V_{CC}",
        "VDD_3V3",
        "+5V_USB",
        "VBUS",
        "VBAT",
        "3V3_MCU",
        "+BATT",
        "VDDA",
        "V+",
        "VSYS",
        "+12V",
        "3P3V",
        "VDD_LED",
    ],
)
def test_supplies(name: str) -> None:
    assert is_supply(name)
    assert not is_ground(name)


@pytest.mark.parametrize(
    "name",
    [
        "3V3_EN",
        "VBAT_SENSE",
        "5V_PG",
        "VBUS_DET",
        "3V3_LED",
        "SDA",
        "LED_12V_PWM",
        "ANALOG_0_10V",
        "IN 0-5V",
        "-12V",
        "VEE",
        "VDD_FB",
        "~{RESET}",
    ],
)
def test_not_positive_supplies(name: str) -> None:
    assert not is_supply(name)


@pytest.mark.parametrize(
    "name",
    [
        "V-",
        "VEE",
        "-12V",
        "-5V",
        "VBAT-",
        "−5V",
        "Neg_Power",
        "PMOD_N12V",
        "VNEG",
        "H_PWR-IN-",
        "DRV_N5V",
    ],
)
def test_negative(name: str) -> None:
    assert is_negative(name)


@pytest.mark.parametrize("name", ["BZ_NEG", "HEATER_0_NEG", "OUT-5V", "D-", "USB_D-", "M1V"])
def test_not_negative(name: str) -> None:
    assert not is_negative(name)


@pytest.mark.parametrize(
    ("name", "volts"),
    [
        ("+3V3", 3.3),
        ("-12V", -12),
        ("PMOD_N12V", -12),
        ("NEG_5V", -5),
        ("ISP-5V", 5),
        ("Buck-3.3V", 3.3),
        ("12V-", None),
        ("VCC", None),
    ],
)
def test_voltages_of_rails(name: str, volts: float | None) -> None:
    assert rail_voltage(name) == volts


def test_pads() -> None:
    assert all(is_pad(name) for name in ("EP", "PAD", "EPAD", "Thermal Pad", "TAB"))
    assert not is_pad("PA0")


@pytest.mark.parametrize(
    ("name", "kind", "main", "any_supply"),
    [
        ("VDD", "power_in", True, True),
        ("VCC", "passive", True, True),
        ("VIN", "power_in", True, True),
        ("V+", "power_in", True, True),
        ("VBAT", "power_in", False, True),
        ("VBUS", "power_in", False, True),
        ("VBUS", "input", False, False),
        ("VDD", "output", False, False),
        ("VREF", "power_in", False, False),
        ("VOUT", "power_out", False, False),
        ("GND", "power_in", False, False),
        ("VDD_CORE", "power_in", False, True),
        ("VCAP_1", "power_in", False, False),
        ("V5", "power_in", True, True),
        ("VDD_MPU_MON", "power_in", False, False),
        ("VDDOTP", "power_in", False, False),
    ],
)
def test_supply_pins(name: str, kind: str, main: bool, any_supply: bool) -> None:
    assert is_main_supply_pin(name, kind) is main
    assert is_supply_pin(name, kind) is any_supply


def test_the_input_of_a_regulator_has_another_voltage() -> None:
    assert rail_voltage("3V3_MCU") == 3.3
    assert rail_voltage("3V3_LP_REG_IN") is None
