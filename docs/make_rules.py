"""Write docs/rules.md from the texts in the code and the examples in the tests.

Run it after a change of a rule: ``python docs/make_rules.py``. A test compares the two.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
TARGET = Path(__file__).with_name("rules.md")

INTRO = """\
# Rules

<!-- Written by docs/make_rules.py. Change the texts in src/kicad_lint/rules. -->

kicad-lint has {count} rules. Each finding has one of three levels:

- **error**: the circuit will not work as drawn, or a part can break.
- **warning**: something is missing or risky, but the board may still work.
- **info**: worth a look. These are hidden unless you add `--show info`.

The level in this table is the usual one. Some findings of a rule can be higher or lower, and the
text of the rule says when.

If a finding is fine for your board, you can silence it in three ways:

- for one part: give the symbol a field called `kicad-lint` with the text `ignore no-supply`.
- for the whole project: write `ignore = ["no-supply"]` into `kicad-lint.toml`.
- for everything that is there today: save it once with `kicad-lint --write-baseline known.json`.
  With `--baseline known.json` you then see only what is new.

| Rule | Level | What it finds |
|---|---|---|
"""


def text() -> str:
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
    from circuits import circuit
    from kicad_lint.lint import lint
    from kicad_lint.rules import RULES
    from test_rules import CASES

    lines = [INTRO.format(count=len(RULES))]
    lines += [f"| [{r.id}](#{r.id}) | {r.severity.value} | {r.title} |\n" for r in RULES.values()]
    for rule in RULES.values():
        _, _, wrong, _ = CASES[rule.id]
        example = next(f for f in lint(circuit(wrong)) if f.rule == rule.id)
        lines.append(f"\n## {rule.id}\n\n**{rule.severity.value}**: {rule.title}\n\n{rule.text}\n")
        lines.append(f"\n> {example.message}  \n> *{example.fix}*\n")
    return "".join(lines)


if __name__ == "__main__":
    TARGET.write_text(text(), encoding="utf-8", newline="\n")
