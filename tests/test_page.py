from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest

from circuits import design
from kicad_lint.check import Result, check, check_file
from kicad_lint.cli import main
from kicad_lint.config import Config, load_config
from kicad_lint.finding import Finding, Problem, Severity
from kicad_lint.report.page import _rich, write_html
from kicad_lint.rules import RULES


def page_of(board: Path) -> str:
    return write_html([check_file(board / "board.kicad_sch", "board.kicad_sch", Config())])


def test_every_finding_has_a_picture(board: Path) -> None:
    page = page_of(board)
    assert "<title>Check of board.kicad_sch: 2 warnings</title>" in page
    assert page.count("<article") == page.count("<figure>") == 2
    assert "R1 has both pins on SDA, so it does nothing." in page
    assert "Sheet Lights, x 80 mm, y 84 mm" in page
    assert f"<summary>{RULES['shorted-part'].title} (shorted-part)</summary>" in page


def test_the_page_needs_no_other_files(board: Path) -> None:
    links = re.findall(r"""(?:src|href|url)\s*[=(]\s*["']?([^"')\s>]+)""", page_of(board))
    assert links
    assert all(link.startswith("https://github.com/usarrahim/kicad-lint") for link in links)


def test_the_setting_on_the_page_accepts_the_finding(board: Path) -> None:
    snippets = re.findall(r"<pre>(\[\[accept.*?)</pre>", page_of(board), re.DOTALL)
    assert len(snippets) == 2
    settings = board / "kicad-lint.toml"
    settings.write_text("\n".join(map(unescape, snippets)), encoding="utf-8")
    result = check_file(board / "board.kicad_sch", "board.kicad_sch", load_config(settings))
    assert result.findings == []
    assert result.accepted == 2


def test_a_net_can_be_accepted_too(tmp_path: Path) -> None:
    made = design("U1 X VDD=+3V3 GND=GND")
    finding = Problem("odd", (made.net("GND"),)).finding("split-ground", Severity.ERROR)
    (snippet,) = re.findall(r"<pre>(.*?)</pre>", write_html([result_with(finding)]), re.DOTALL)
    settings = tmp_path / "kicad-lint.toml"
    settings.write_text(unescape(snippet), encoding="utf-8")
    (entry,) = load_config(settings).accepted
    assert entry.covers(finding)


def result_with(*findings: Finding) -> Result:
    made = design("U1 X VDD=+3V3 GND=GND")
    return Result(Path("a.kicad_sch"), "a.kicad_sch", made, list(findings))


def test_texts_from_the_schematic_are_escaped() -> None:
    problem = Problem("<script>alert(1)</script>", (), "a & b", evidence='"x" <b>')
    page = write_html([result_with(problem.finding("split-ground", Severity.ERROR))])
    assert "<script" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "a &amp; b" in page


def test_schematics_without_problems_are_listed_at_the_end(board: Path) -> None:
    dirty = check_file(board / "board.kicad_sch", "board.kicad_sch", Config())
    page = write_html([result_with(), dirty])
    assert "2 warnings in 2 schematics." in page
    assert page.index("<h2>board.kicad_sch</h2>") < page.index("<h2>No problems found</h2>")
    assert "<li>a.kicad_sch</li>" in page
    alone = write_html([result_with()])
    assert "1 part on 0 sheets, no problems found" in alone


def test_reading_problems_are_shown() -> None:
    result = result_with()
    result.design.problems.append("sheet <x> is missing")
    assert "Could not read everything: sheet &lt;x&gt; is missing" in write_html([result])


def test_a_lost_sheet_file_only_costs_the_picture(board: Path) -> None:
    result = check_file(board / "board.kicad_sch", "board.kicad_sch", Config())
    (board / "lights.kicad_sch").unlink()
    page = write_html([result])
    assert page.count("<article") == 2
    assert page.count("<figure>") == 1


def test_html_from_the_command_line(board: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["-o", "report.html"]) == 0
    assert Path("report.html").read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    capsys.readouterr()
    main(["--format", "html"])
    assert capsys.readouterr().out.startswith("<!DOCTYPE html>")


def test_rule_texts() -> None:
    text = "One `a < b`\nand more.\n\n- first\n- second\n  line\n\n    code {\n      x"
    assert _rich(text) == (
        "<p>One <code>a &lt; b</code> and more.</p>"
        "<ul><li>first</li><li>second line</li></ul>"
        "<pre>code {\n  x</pre>"
    )


def test_a_circuit_without_drawing(board: Path) -> None:
    """Designs that do not come from a file have no places."""
    made = design("R1 10k SDA SDA")
    findings, _ = check(made, Config())
    page = write_html([Result(Path("x.kicad_sch"), "x.kicad_sch", made, findings)])
    assert "<article" in page
    assert "<figure>" not in page
