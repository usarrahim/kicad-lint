import json
import subprocess
import sys
from pathlib import Path

import pytest

from kicad_lint import __version__
from kicad_lint.cli import main
from kicad_lint.rules import RULES


def test_reports_the_mistakes(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0  # two warnings
    text = capsys.readouterr().out
    assert "hardware/board.kicad_sch  (2 parts, 2 sheets)" in text
    assert "warning: R1 has both pins on SDA, so it does nothing. [shorted-part]" in text
    assert "Where: sheet Lights, x 80 mm, y 84 mm" in text
    assert "2 warnings.\n" in text


def test_exit_codes(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--fail-on", "warning"]) == 1
    assert main(["--fail-on", "warning", "--ignore", "shorted-part"]) == 0
    assert main(["--fail-on", "warning", "--show", "error"]) == 1
    assert "Not listed: 2 warnings. Add --show warning to see them." in capsys.readouterr().out
    assert main(["nowhere"]) == 2
    assert "nowhere does not exist" in capsys.readouterr().err
    assert main(["--ignore", "nothing"]) == 2


def test_settings_file(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings = board / "kicad-lint.toml"
    settings.write_text('fail-on = "warning"\n[[accept]]\nrule = "shorted-part"\nparts = ["R1"]')
    assert main([]) == 1
    text = capsys.readouterr().out
    assert "R1" not in text
    assert "1 warning.\nAccepted in the settings or in the schematic: 1." in text
    assert main(["--fail-on", "never"]) == 0
    other = board / "other.toml"
    other.write_text("")
    assert main(["--config", str(other)]) == 0


def test_baseline(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--write-baseline", "known.json"]) == 0
    assert "Wrote 2 findings to known.json." in capsys.readouterr().out
    assert main(["--baseline", "known.json", "--fail-on", "warning"]) == 0
    text = capsys.readouterr().out
    assert "No problems found.\nAlready in the baseline: 2." in text

    known = json.loads(Path("known.json").read_text(encoding="utf-8"))
    known["schematics"]["hardware/board.kicad_sch"].pop()
    Path("known.json").write_text(json.dumps(known), encoding="utf-8")
    assert main(["--baseline", "known.json", "--fail-on", "warning"]) == 1

    Path("known.json").write_text("[]", encoding="utf-8")
    assert main(["--baseline", "known.json"]) == 2
    assert main(["--baseline", "missing.json"]) == 2


def test_json(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--format", "json"])
    report = json.loads(capsys.readouterr().out)
    assert report["version"] == __version__
    assert report["summary"] == {"error": 0, "warning": 2, "info": 0}
    (schematic,) = report["schematics"]
    assert schematic["file"] == "hardware/board.kicad_sch"
    first, second = schematic["findings"]
    assert first["parts"] == ["R1"]
    assert first["place"]["file"] == "hardware/board.kicad_sch"
    assert second["place"] == {
        "file": "hardware/lights.kicad_sch",
        "sheet": "/Lights/",
        "x": 80,
        "y": 83.81,
    }


def test_sarif(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--format", "sarif"])
    (run,) = json.loads(capsys.readouterr().out)["runs"]
    assert [rule["id"] for rule in run["tool"]["driver"]["rules"]] == list(RULES)
    first, second = run["results"]
    assert run["tool"]["driver"]["rules"][first["ruleIndex"]]["id"] == "shorted-part"
    assert first["level"] == "warning"
    assert len(first["partialFingerprints"]["kicadLint/v1"]) == 16
    where = second["locations"][0]["physicalLocation"]
    assert where["artifactLocation"]["uri"] == "hardware/lights.kicad_sch"
    lines = (board / "lights.kicad_sch").read_text(encoding="utf-8").splitlines()
    assert '"R9"' in lines[where["region"]["startLine"] - 1]


def test_github_annotations(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["--format", "github"])
    first, second, total = capsys.readouterr().out.splitlines()
    assert first.startswith("::warning file=hardware/board.kicad_sch,line=2,title=shorted-part::")
    assert "%0A" in first
    assert second.startswith("::warning file=hardware/lights.kicad_sch,line=2,")
    assert total == "2 warnings."


def test_reports_in_files(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-o", "a.json", "-o", "a.sarif", "-o", "a.md", "-o", "a.txt"]) == 0
    assert "warning:" in capsys.readouterr().out
    assert json.loads(Path("a.json").read_text(encoding="utf-8"))["tool"] == "kicad-lint"
    assert "sarif" in Path("a.sarif").read_text(encoding="utf-8")
    assert "| warning | R1 has both pins on SDA" in Path("a.md").read_text(encoding="utf-8")
    assert "\x1b" not in Path("a.txt").read_text(encoding="utf-8")
    assert main(["-o", "report.pdf"]) == 2
    assert "must end in one of" in capsys.readouterr().err


def test_a_broken_file_does_not_hide_the_others(
    board: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = board / "broken"
    broken.mkdir()
    (broken / "broken.kicad_pro").write_text("{}")
    (broken / "broken.kicad_sch").write_text("(kicad_sch (version")
    assert main([]) == 2
    output = capsys.readouterr()
    assert "R1 has both pins" in output.out
    assert "broken.kicad_sch cannot be read" in output.err


def test_a_missing_sheet_is_reported(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (board / "lights.kicad_sch").unlink()
    main([])
    text = capsys.readouterr().out
    assert "Could not read everything: sheet /Lights/: file lights.kicad_sch is missing" in text


def test_lists_and_explains_rules(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--list-rules"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == len(RULES)
    assert main(["--explain", "usb-c-cc"]) == 0
    text = capsys.readouterr().out
    assert text.startswith("usb-c-cc (error): ")
    assert 'ignore = ["usb-c-cc"]' in text
    assert main(["--explain", "usb-cc"]) == 2
    assert "Did you mean 'usb-c-cc'?" in capsys.readouterr().err


def test_color(
    board: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    main([])
    assert "\x1b[33;1mwarning\x1b[0m:" in capsys.readouterr().out
    monkeypatch.setenv("NO_COLOR", "1")
    main([])
    assert "\x1b" not in capsys.readouterr().out


def test_prints_special_characters_on_old_consoles() -> None:
    """A Turkish Windows has no ohm sign in its character set."""
    command = [sys.executable, "-m", "kicad_lint", "--explain", "usb-c-cc"]
    env = {"PYTHONPATH": str(Path(__file__).parents[1] / "src"), "PYTHONIOENCODING": "cp1254"}
    result = subprocess.run(command, capture_output=True, env=env, check=True)
    assert "5.1 kΩ" in result.stdout.decode("utf-8")
