"""One HTML page with a drawing for every finding. It needs no other files and no internet."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from html import escape

from .. import __version__
from ..check import Result
from ..draw import STYLE, Drawing
from ..finding import Finding, Severity
from ..read.sexpr import SExprError
from ..rules import RULES
from . import REPOSITORY, WORDS, counted, plural, remarks, rule_url, summary, totals

_STYLE = """
:root{color-scheme:light dark;--back:#fff;--card:#fff;--text:#1f2328;--soft:#59636e;
--rim:#d1d9e0;--code:#f2f4f6;--link:#0b5cad;--error:#c62433;--warning:#9a6400;--info:#0b5cad}
@media (prefers-color-scheme:dark){:root{--back:#0d1117;--card:#151b23;--text:#e6edf3;
--soft:#9198a1;--rim:#3d444d;--code:#212830;--link:#6cb0ff;--error:#ff7b72;--warning:#e3a93b;
--info:#6cb0ff}}
*{box-sizing:border-box}
body{margin:0 auto;padding:32px 20px 60px;max-width:980px;background:var(--back);color:var(--text);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
h1{font-size:28px;margin:0 0 4px}h2{font-size:20px;margin:44px 0 2px;overflow-wrap:anywhere}
p{margin:6px 0}a{color:var(--link)}
.soft{color:var(--soft);font-size:14px}
.pick{position:absolute;opacity:0}
nav{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0 0}
nav label{border:1px solid var(--rim);border-radius:99px;padding:4px 14px;cursor:pointer;
user-select:none}
nav b{margin-right:4px}
article{background:var(--card);border:1px solid var(--rim);border-left-width:5px;border-radius:8px;
margin:16px 0;padding:14px 18px 16px;break-inside:avoid}
article h3{font-size:16px;margin:0;font-weight:600}
.error{border-left-color:var(--error)}.warning{border-left-color:var(--warning)}
.info{border-left-color:var(--info)}
.word{font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.04em}
.error .word,b.error{color:var(--error)}.warning .word,b.warning{color:var(--warning)}
.info .word,b.info{color:var(--info)}
figure{margin:12px 0 0;border:1px solid var(--rim);border-radius:6px;overflow:hidden}
figure svg{display:block;width:100%;height:auto}
figcaption{padding:4px 10px;font-size:13px;color:var(--soft);border-top:1px solid var(--rim)}
details{margin-top:10px}summary{cursor:pointer;color:var(--link);font-size:14px}
details>div{padding:2px 0 0 14px;font-size:15px}
code,pre{background:var(--code);border-radius:4px;font:13px/1.5 ui-monospace,Consolas,monospace}
code{padding:1px 5px}pre{padding:10px 12px;overflow:auto;margin:6px 0}
footer{margin-top:44px;border-top:1px solid var(--rim);padding-top:12px}
#show-error:not(:checked)~main .error,#show-warning:not(:checked)~main .warning,
#show-info:not(:checked)~main .info{display:none}
#show-error:not(:checked)~header [for=show-error],#show-info:not(:checked)~header [for=show-info],
#show-warning:not(:checked)~header [for=show-warning]{opacity:.45;text-decoration:line-through}
.pick:focus-visible~header nav{outline:2px solid var(--link);outline-offset:4px;border-radius:8px}
"""


def write_html(results: Sequence[Result]) -> str:
    counts = totals(results)
    present = [severity for severity in Severity if counts[severity]]
    boxes = "".join(
        f'<input class="pick" type="checkbox" id="show-{s}" checked aria-label="Show {WORDS[s]}s">'
        for s in present
    )
    labels = "".join(
        f'<label for="show-{s}"><b class="{s}">{counts[s]}</b>'
        f"{plural(counts[s], WORDS[s]).partition(' ')[2]}</label>"
        for s in present
    )
    notes = "".join(f'<p class="soft">{escape(text)}</p>' for text in remarks(results))
    alone = len(results) == 1
    shown = [result for result in results if alone or not _is_clean(result)]
    sections = "".join(piece for result in shown for piece in _section(result))
    names = "".join(f"<li>{escape(r.name)}</li>" for r in results if _is_clean(r) and not alone)
    if names:
        sections += f"<section><h2>No problems found</h2><ul>{names}</ul></section>\n"
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(_title(results))}</title><style>{_STYLE}{STYLE}</style></head>\n"
        f"<body>{boxes}<header><h1>{escape(_heading(results))}</h1>"
        f"<p>{escape(summary(results))}</p><nav>{labels}</nav>{notes}</header>\n"
        f"<main>{sections}</main>\n"
        f'<footer class="soft">Written by <a href="{REPOSITORY}">kicad-lint</a> {__version__}. '
        "It can miss mistakes and it can be wrong, so look at every finding yourself.</footer>"
        "</body></html>\n"
    )


def _heading(results: Sequence[Result]) -> str:
    return f"Check of {results[0].name}" if len(results) == 1 else "Schematic check"


def _title(results: Sequence[Result]) -> str:
    return f"{_heading(results)}: {counted(totals(results)) or 'no problems found'}"


def _is_clean(result: Result) -> bool:
    return not result.findings and not result.design.problems


def _section(result: Result) -> Iterator[str]:
    design = result.design
    size = f"{plural(len(design.parts), 'part')} on {plural(len(design.sheets), 'sheet')}"
    numbers = counted(totals([result])) or "no problems found"
    yield f'<section><h2>{escape(result.name)}</h2><p class="soft">{size}, {numbers}</p>'
    for problem in design.problems:
        yield f"<p>Could not read everything: {escape(problem)}</p>"
    pictures = _Pictures(result)
    for finding in result.findings:
        yield _article(finding, pictures)
    yield "</section>\n"


def _article(finding: Finding, pictures: _Pictures) -> str:
    severity, rule = finding.severity, RULES[finding.rule]
    lines = [
        f'<article class="{severity}"><span class="word">{WORDS[severity]}</span>',
        f"<h3>{escape(finding.message)}</h3>",
    ]
    if finding.fix:
        lines.append(f"<p>{escape(finding.fix)}</p>")
    if finding.evidence:
        lines.append(f'<p class="soft">Source: {escape(finding.evidence)}</p>')
    lines += pictures.of(finding)
    lines.append(
        f"<details><summary>{escape(rule.title)} ({rule.id})</summary><div>{_rich(rule.text)}"
        f'<p class="soft">If this is fine on your board, write into kicad-lint.toml:</p>'
        f"<pre>{escape(_accept(finding))}</pre>"
        f'<p class="soft"><a href="{rule_url(rule.id)}">More about this rule</a></p>'
        "</div></details></article>"
    )
    return "".join(lines)


def _accept(finding: Finding) -> str:
    """The setting that accepts a finding."""
    names = ("parts", finding.parts) if finding.parts else ("nets", finding.nets)
    listed = ", ".join(json.dumps(name, ensure_ascii=False) for name in names[1])
    return f'[[accept]]\nrule = "{finding.rule}"\n{names[0]} = [{listed}]\nreason = ""'


class _Pictures:
    """Draws the sheets of one schematic. Every sheet is read only once."""

    def __init__(self, result: Result) -> None:
        self._result = result
        self._drawings: dict[str, Drawing | None] = {}

    def of(self, finding: Finding) -> Iterator[str]:
        if finding.place is None:
            return
        # Copies of a sheet look the same, and one sheet is enough to see what is meant.
        sheet = finding.place.sheet
        places = [place for place in finding.places if place.sheet == sheet]
        drawing = self._sheet(sheet, finding.place.file)
        if drawing is None:
            return
        for window, marks in drawing.windows(places):
            where = "" if sheet == "/" else f"Sheet {sheet.strip('/')}, "
            x, y = marks[0].x, marks[0].y
            yield (
                f"<figure>{drawing.svg(window, marks, finding.message)}"
                f"<figcaption>{escape(where)}x {x:.0f} mm, y {y:.0f} mm</figcaption></figure>"
            )

    def _sheet(self, sheet: str, file: str) -> Drawing | None:
        if sheet not in self._drawings:
            refs = {}
            for part in self._result.design.parts:
                for place in (part.place, *(pin.place for pin in part.pins)):
                    if place and place.sheet == sheet and place.uuid:
                        refs[place.uuid] = part.ref
            try:
                self._drawings[sheet] = Drawing(self._result.sheet_text(file), refs)
            except SExprError:
                self._drawings[sheet] = None
        return self._drawings[sheet]


def _rich(text: str) -> str:
    """The Markdown of the rule texts: paragraphs, lists, links and code."""
    blocks = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.split("\n")
        if block.startswith("- "):
            items = re.split(r"\n(?=- )", block)
            blocks.append("<ul>" + "".join(f"<li>{_inline(i[2:])}</li>" for i in items) + "</ul>")
        elif all(line.startswith("    ") for line in lines):
            blocks.append("<pre>" + escape("\n".join(line[4:] for line in lines)) + "</pre>")
        else:
            blocks.append(f"<p>{_inline(block)}</p>")
    return "".join(blocks)


def _inline(text: str) -> str:
    text = re.sub(r"(`+)(.+?)\1", r"<code>\2</code>", escape(" ".join(text.split())))
    return re.sub(r"https://[\w./-]+\w", r'<a href="\g<0>">\g<0></a>', text)
