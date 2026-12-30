import pytest

from circuits import circuit, design
from kicad_lint.model import Part
from kicad_lint.parts import PartData, data_for, find, part_numbers, table


@pytest.mark.parametrize(
    ("name", "doc"),
    [
        ("AMS1117-3.3", "Advanced Monolithic Systems AMS1117"),
        ("ams1117-3.3", "Advanced Monolithic Systems AMS1117"),
        ("TLV75733PDBV", "Texas Instruments SBVS322C"),
        ("ESP32-WROOM-32E-N8", "Espressif ESP32-WROOM-32E v2.1"),
        ("ESP32-WROOM-32", "Espressif ESP32 v5.3"),
        ("ESP32-S3", "Espressif ESP32-S3 v2.2"),
        ("STM32F103C8T6", "STMicroelectronics DS5319 Rev 20"),
        ("SN74HC595DR", "Texas Instruments SCLS041J"),
        ("74HC595", "Texas Instruments SCLS041J"),
        ("LIS2DH12TR", "STMicroelectronics DocID025056 Rev 6"),
    ],
)
def test_finds_a_part_number(name: str, doc: str) -> None:
    found = find(name)
    assert found is not None
    assert found.doc == doc


@pytest.mark.parametrize(
    "name",
    ["", "100nF", "LM3581", "TPS543310", "ESP32-S3-DevKitC-1", "74HC5950", "STM32", "U1", "+3V3"],
)
def test_does_not_guess(name: str) -> None:
    assert find(name) is None


def _all_limits() -> list[tuple[str, PartData]]:
    entries = []
    for pattern, data in table():
        entries.append((pattern.pattern, data))
        entries += [(f"{pattern.pattern} {name}", own) for name, own in data.pins]
    return entries


def test_the_numbers_of_the_table_make_sense() -> None:
    for name, data in _all_limits():
        if data.supply:
            assert 0 <= data.supply.low <= data.supply.high, name
        if data.supply and data.supply_max:
            assert data.supply.high <= data.supply_max.volts, name
        for level in (data.supply_max, data.dropout, data.ref, data.io_max, data.io_over):
            assert level is None or 0 < level.volts <= 100, name
        for limit in (data.supply, data.supply_max, data.dropout, data.ref, data.io_max):
            assert limit is None or limit.page > 0, name
        assert data.ref_to in ("ground", "output"), name
        assert data.dropout is None or data.dropout.volts <= 3, name
        assert data.ref is None or 0.2 <= data.ref.volts <= 2.5, name


def test_every_entry_has_a_source_and_a_limit() -> None:
    for pattern, data in table():
        assert data.doc, pattern.pattern
        assert data.pins or data != PartData(data.doc), pattern.pattern


def test_names_come_from_value_then_part_number_then_symbol() -> None:
    part = Part("U1", "3.3V LDO", "Regulator_Linear:AP2112K-3.3", fields={"MPN": "AP2112K-3.3TRG1"})
    assert list(part_numbers(part)) == ["3.3V LDO", "AP2112K-3.3TRG1"]
    part = Part("U1", "AP2112K", "Regulator_Linear:AP2112K-3.3")
    assert list(part_numbers(part)) == ["AP2112K", "AP2112K-3.3"]


def test_the_symbol_does_not_count_if_the_value_names_another_part() -> None:
    assert data_for(Part("U1", "XYZ1234", "Regulator_Linear:AMS1117-3.3")) is None
    assert data_for(Part("U1", "LDO", "Regulator_Linear:AMS1117-3.3")) is not None


def test_ready_made_boards_have_other_limits_than_their_chip() -> None:
    assert data_for(Part("U1", "BME280", "Sensor:BME280")) is not None
    assert data_for(Part("U1", "BME280", "Sensor:BME280_Breakout")) is None
    assert (
        data_for(
            Part("U1", "BME280", "x:BME280", footprint="Connector_PinHeader_2.54mm:PinHeader_1x04")
        )
        is None
    )


def test_limits_of_single_pins() -> None:
    part = design("U1 TPS54331 VIN=+12V EN=$1 GND=GND").part("U1")
    data = data_for(part)
    assert data is not None
    enable, supply = (next(p for p in part.pins if p.name == name) for name in ("EN", "VIN"))
    assert data.at(enable).io_max == (6.0, 4)
    assert data.at(supply) is data


def test_the_source_names_document_and_page() -> None:
    data = find("LM2596S-ADJ")
    assert data is not None
    assert data.diode is not None
    assert data.source(data.diode) == "Texas Instruments SNVS124G, page 6"


def test_the_table_makes_a_chip_a_regulator() -> None:
    assert len(circuit("U1 LM317 VI=+12V VO=+5V ADJ=$1").regulators) == 1
