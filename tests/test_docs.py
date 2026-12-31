"""The documentation has to fit the code."""

from __future__ import annotations

import runpy
from pathlib import Path

DOCS = Path(__file__).parent.parent / "docs"


def test_rule_texts_are_up_to_date() -> None:
    expected = runpy.run_path(str(DOCS / "make_rules.py"))["text"]()
    message = "run python docs/make_rules.py"
    assert (DOCS / "rules.md").read_text(encoding="utf-8") == expected, message
