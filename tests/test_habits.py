import pytest

from circuits import circuit
from kicad_lint.habits import family, table, ways
from kicad_lint.model import Part


@pytest.mark.parametrize(
    ("value", "symbol", "name"),
    [
        ("AMS1117-3.3", "Regulator_Linear:AMS1117-3.3", "AMS1117"),
        ("MCP73831-2-OT", "Battery_Management:MCP73831-2-OT", "MCP73831"),
        ("TP4056", "lib:TP4056-42-ESOP8", "TP4056"),
        ("USBLC6-2SC6", "Power_Protection:USBLC6-2SC6", "USBLC6"),
        ("MT3608", "lib:MT3608", "MT3608"),
        ("SN74HC595DR", "74xx:74HC595", "74HC595"),
        ("CD4051BE", "4xxx:4051", "CD4051"),
        ("STM32F103C8T6", "MCU_ST_STM32F1:STM32F103C8Tx", "STM32F103"),
        ("ESP32-S3-WROOM-1-N8R8", "RF_Module:ESP32-S3-WROOM-1", "ESP32S3WROOM"),
        ("W25Q128JVS", "Memory_Flash:W25Q128JVS", "W25Q128"),
        ("Charger", "Battery_Management:MCP73831-2-OT", "MCP73831"),
        ("BME280", "lib:BME280_Module", None),
        ("LDO", "lib:LDO", None),
    ],
)
def test_family(value: str, symbol: str, name: str | None) -> None:
    assert family(Part("U1", value, symbol)) == name


def test_the_table_agrees_with_itself() -> None:
    assert len(table()) > 40
    for name, pins in table().items():
        assert family(Part("U1", name, f"lib:{name}")) == name
        for pin, habits in pins.items():
            assert habits, (name, pin)
            for yes, count in habits.values():
                assert count >= 9
                assert 0.93 * count <= yes <= count


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("U1 X A=", {"open"}),
        ("U1 X A=GND", {"ground"}),
        ("U1 X A=+3V3", {"supply"}),
        ("U1 X A=B\nR1 10k B GND\nC1 1uF B GND", {"down", "capacitor"}),
        ("U1 X A=B\nR1 10k B +3V3", {"up"}),
        ("U1 X A=B\nU2 Y A=B", set()),
    ],
)
def test_ways(text: str, found: set[str]) -> None:
    c = circuit(text)
    assert ways(c, c.design.part("U1").pins[0]) == found
