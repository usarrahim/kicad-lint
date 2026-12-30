from pathlib import Path

import pytest

from circuits import design
from kicad_lint.check import check
from kicad_lint.config import Accepted, Config, ConfigError, find_config, load_config
from kicad_lint.finding import Finding, Severity
from kicad_lint.rules import RULES

SHORTED = "R1 1k A A\nR2 1k B B"


def config(tmp_path: Path, text: str) -> Config:
    file = tmp_path / "kicad-lint.toml"
    file.write_text(text, encoding="utf-8")
    return load_config(file)


def found(settings: Config, drawing: str = SHORTED) -> list[Finding]:
    return check(design(drawing), settings)[0]


def test_nothing_set(tmp_path: Path) -> None:
    assert config(tmp_path, "") == Config()
    assert Config().rules == tuple(RULES)


def test_choosing_rules(tmp_path: Path) -> None:
    assert "shorted-part" not in config(tmp_path, 'ignore = ["shorted-part"]').rules
    assert config(tmp_path, 'select = ["shorted-part", "usb-c-cc"]').rules == (
        "shorted-part",
        "usb-c-cc",
    )


def test_other_settings(tmp_path: Path) -> None:
    settings = config(
        tmp_path,
        'show = "info"\nfail-on = "never"\nbaseline = "known.json"\n'
        "[severity]\nshorted-part = 'error'\n[voltages]\nVSYS = 4.2",
    )
    assert settings.show is Severity.INFO
    assert settings.fail_on is None
    assert settings.baseline == tmp_path / "known.json"
    assert settings.voltages == {"VSYS": 4.2}
    assert [finding.severity for finding in found(settings)] == ["error", "error"]


def test_voltages_reach_the_rules(tmp_path: Path) -> None:
    drawing = "J1 Conn_01x02 1=VMAIN 2=GND\nU1 W25Q32JV VCC=VMAIN GND=GND\nC1 1uF VMAIN GND"
    settings = config(tmp_path, "[voltages]\nVMAIN = 5")
    assert "supply-voltage" not in [f.rule for f in found(Config(), drawing)]
    assert "supply-voltage" in [f.rule for f in found(settings, drawing)]


@pytest.mark.parametrize(
    ("entry", "left"),
    [
        ('parts = ["R1"]', ["R2"]),
        ('parts = ["R*"]', []),
        ('nets = ["B"]', ["R1"]),
        ('parts = ["R1"]\nnets = ["B"]', ["R1", "R2"]),
        ('reason = "a drawing for a test"', []),
    ],
)
def test_accepting_findings(tmp_path: Path, entry: str, left: list[str]) -> None:
    settings = config(tmp_path, f'[[accept]]\nrule = "shorted-part"\n{entry}')
    assert [finding.parts[0] for finding in found(settings)] == left


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("ignore shorted-part", ["R2"]),
        ("shorted-part, usb-c-cc", ["R2"]),
        ("ignore", ["R2"]),
        ("all", ["R2"]),
        ("ignore usb-c-cc", ["R1", "R2"]),
    ],
)
def test_accepting_findings_in_the_schematic(text: str, left: list[str]) -> None:
    made = design(SHORTED)
    made.part("R1").fields["KiCad-Lint"] = text
    findings, accepted = check(made, Config())
    assert [finding.parts[0] for finding in findings] == left
    assert accepted == 2 - len(left)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("select = [", "kicad-lint.toml"),
        ("ingore = []", "unknown setting 'ingore'. Did you mean 'ignore'"),
        ('ignore = ["usb-cc"]', "there is no rule 'usb-cc'. Did you mean 'usb-c-cc'"),
        ("ignore = 5", "must be a list of names"),
        ('show = "all"', "show must be error, warning or info"),
        ('fail-on = "sometimes"', "fail-on must be error, warning, info or never"),
        ("severity = 5", "must be a table"),
        ('[voltages]\nVSYS = "4.2 V"', "the voltage of VSYS must be a number"),
        ("[[accept]]\nparts = ['R1']", "needs a rule"),
        ('accept = ["R1"]', r"written as \[\[accept\]\]"),
        ("[[accept]]\nrule = 'usb-c-cc'\nwhy = 'x'", "unknown key 'why'"),
        ("baseline = 5", "must be a file name"),
    ],
)
def test_says_what_is_wrong(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        config(tmp_path, text)


def test_finds_the_nearest_file(tmp_path: Path) -> None:
    folder = tmp_path / "repo" / "hardware" / "board"
    folder.mkdir(parents=True)
    (tmp_path / "repo" / ".git").mkdir()
    (tmp_path / "kicad-lint.toml").write_text("")
    assert find_config(folder / "x.kicad_sch") is None  # stops at the repository
    (tmp_path / "repo" / "kicad-lint.toml").write_text("")
    assert find_config(folder / "x.kicad_sch") == tmp_path / "repo" / "kicad-lint.toml"


def test_a_rule_name_alone_accepts_everything() -> None:
    finding = Finding("shorted-part", Severity.WARNING, "", parts=("R1",))
    assert Accepted("shorted-part").covers(finding)
    assert not Accepted("usb-c-cc").covers(finding)
