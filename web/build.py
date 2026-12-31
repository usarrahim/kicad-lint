"""Builds the web page into ``web/site``. Needs the package ``build``.

To try it: ``python web/build.py`` and then ``python -m http.server -d web/site``.
"""

from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent
SITE = HERE / "site"
EXAMPLE = ROOT / "examples" / "plant-watering" / "plant-watering.kicad_sch"


def main() -> None:
    shutil.rmtree(SITE, ignore_errors=True)
    SITE.mkdir()
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", SITE, ROOT],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    wheel = next(SITE.glob("*.whl"))

    sys.path.insert(0, str(ROOT / "src"))
    from kicad_lint import __version__
    from kicad_lint.cli import main as check
    from kicad_lint.rules import RULES

    page = SITE / "example.html"
    with contextlib.redirect_stdout(io.StringIO()), contextlib.chdir(EXAMPLE.parent):
        check([EXAMPLE.name, "--fail-on", "never", "-o", str(page)])
    text = page.read_text(encoding="utf-8").replace("<head>", '<head><base target="_blank">', 1)
    page.write_text(text, encoding="utf-8", newline="\n")

    index = (HERE / "index.html").read_text(encoding="utf-8")
    for name, value in {
        "wheel": wheel.name,
        "rules": str(len(RULES)),
        "version": __version__,
    }.items():
        index = index.replace(f"{{{{{name}}}}}", value)
    (SITE / "index.html").write_text(index, encoding="utf-8", newline="\n")
    for name in ("style.css", "page.js", "worker.js", "icon.svg"):
        shutil.copy(HERE / name, SITE / name)
    print(f"Wrote {SITE}")


if __name__ == "__main__":
    main()
