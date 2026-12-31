import pytest

from kicad_lint.model import Part
from kicad_lint.regulators import fixed_output, part_output


@pytest.mark.parametrize(
    ("name", "volts"),
    [
        ("AMS1117-3.3", 3.3),
        ("LM1117 3.3V", 3.3),
        ("SPX3819M5-L-3-3", 3.3),
        ("LM7805", 5.0),
        ("L78L12", 12.0),
        ("L7905CV", -5.0),
        ("LM2940S-5.0", 5.0),
        ("LM2990S-5.0", -5.0),
        ("XC6206P332MR", 3.3),
        ("ME6211C33M5G-N", 3.3),
        ("MCP1700T-3302E/TT", 3.3),
        ("RT9013-33GB", 3.3),
        ("HT7333-A", 3.3),
        ("AP2112K-3.3TRG1", 3.3),
        ("AP2112K-1.8", 1.8),
        ("TLV75533PDBV", 3.3),
        ("TLV1117-33", 3.3),
        ("LD1117S33TR", 3.3),
        ("LP5907MFX-3.3", 3.3),
        ("LM2596S-5", 5.0),
        ("LM2596T-12", 12.0),
        ("AP63203WU-7", 3.3),
        ("AP63205WU", 5.0),
        ("R-78E5.0-0.5", 5.0),
        ("OKI-78SR-3.3/1.5-W36-C", 3.3),
        ("OKI-78SR-5_1.5-W36H-C", 5.0),
        ("NCP1117-3.3_SOT223", 3.3),
        ("TPS62132", 3.3),
        ("TPS62161DSG", 1.8),
    ],
)
def test_reads_the_output_voltage(name: str, volts: float) -> None:
    assert fixed_output(name) == volts


@pytest.mark.parametrize(
    "name",
    [
        "AMS1117-ADJ",
        "LM2596S-ADJ",
        "TPS7A2001",
        "XC6206PXXXMR",
        "MT3608",
        "TPS54331",
        "LM317",
        "REF3033",
        "XC6190",
        "TPS62130",
        "INA219",
        "MCP1501-25",
    ],
)
def test_knows_when_it_cannot_tell(name: str) -> None:
    assert fixed_output(name) is None


def test_the_value_counts_more_than_the_symbol() -> None:
    assert part_output(Part("U1", "AMS1117-5.0", "Regulator_Linear:AMS1117-3.3")) == 5.0
    assert part_output(Part("U1", "AMS1117", "Regulator_Linear:AMS1117-3.3")) == 3.3
    assert part_output(Part("U1", "LDO", "Regulator_Linear:AMS1117-3.3")) == 3.3
    assert part_output(Part("U1", "LM317", "Regulator_Linear:AMS1117-3.3")) is None
