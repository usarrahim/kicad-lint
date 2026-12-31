"""The ``kicad-lint`` command."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from . import __version__
from .baseline import Known, read_baseline, write_baseline
from .check import Result, check_file, worst
from .config import (
    NEVER,
    Config,
    ConfigError,
    check_rules,
    choose_rules,
    find_config,
    load_config,
    parse_fail_on,
)
from .finding import Finding, Severity
from .project import find_schematics
from .read.sch_file import SchematicError
from .report.data import write_json
from .report.github import write_github, write_markdown
from .report.page import write_html
from .report.sarif import write_sarif
from .report.text import write_text
from .rules import RULES

FOUND, FAILED = 1, 2
"""Exit codes: there are findings, and the check itself did not work."""

_WRITERS: dict[str, Callable[[Sequence[Result]], str]] = {
    "text": write_text,
    "json": write_json,
    "sarif": write_sarif,
    "github": write_github,
    "markdown": write_markdown,
    "html": write_html,
}
_BY_SUFFIX = {
    ".txt": "text",
    ".json": "json",
    ".sarif": "sarif",
    ".md": "markdown",
    ".html": "html",
}
_SEVERITIES = [severity.value for severity in Severity]


def main(argv: Sequence[str] | None = None) -> int:
    _use_utf8()
    options = _parser().parse_args(argv)
    try:
        if options.list_rules:
            print(_rule_list(), end="")
            return 0
        if options.explain:
            check_rules([options.explain])
            print(_explanation(options.explain), end="")
            return 0
        return _run(options)
    except (ConfigError, SchematicError) as error:
        print(f"kicad-lint: {error}", file=sys.stderr)
        return FAILED
    except BrokenPipeError:  # for example when the reader is "head"
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kicad-lint",
        description="Finds mistakes in KiCad schematics that the electrical rules check of KiCad"
        " cannot see.",
        epilog="Exit code 0: nothing serious found. 1: there are errors (see --fail-on)."
        " 2: the check did not work.",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        metavar="PATH",
        help="schematic, project or folder (default: this folder)",
    )
    parser.add_argument("--version", action="version", version=f"kicad-lint {__version__}")

    rules = parser.add_argument_group("rules")
    rules.add_argument("--list-rules", action="store_true", help="list all rules and stop")
    rules.add_argument("--explain", metavar="RULE", help="explain a rule and stop")
    rules.add_argument(
        "--select", action="append", metavar="RULES", help="run only these rules (a,b,c)"
    )
    rules.add_argument(
        "--ignore", action="append", metavar="RULES", help="do not run these rules (a,b,c)"
    )
    rules.add_argument(
        "--config", type=Path, metavar="FILE", help="settings (default: nearest kicad-lint.toml)"
    )

    output = parser.add_argument_group("output")
    output.add_argument(
        "-f", "--format", choices=list(_WRITERS), default="text", help="what to print"
    )
    output.add_argument(
        "-o",
        "--output",
        action="append",
        type=Path,
        default=[],
        metavar="FILE",
        help=f"also write a report, the ending decides on the format: {' '.join(_BY_SUFFIX)}",
    )
    output.add_argument(
        "--show", choices=_SEVERITIES, help="lowest severity to list (default: warning)"
    )
    output.add_argument(
        "--fail-on",
        choices=[*_SEVERITIES, NEVER],
        help="lowest severity that gives exit code 1 (default: error)",
    )

    known = parser.add_argument_group("known findings")
    known.add_argument(
        "--baseline", type=Path, metavar="FILE", help="report only what this file does not list"
    )
    known.add_argument(
        "--write-baseline", type=Path, metavar="FILE", help="write all findings to a file and stop"
    )
    return parser


def _run(options: argparse.Namespace) -> int:
    for file in options.output:
        if file.suffix not in _BY_SUFFIX:
            endings = " ".join(_BY_SUFFIX)
            raise ConfigError(f"{file}: the name of a report must end in one of {endings}")
    fixed = _with_options(load_config(options.config), options) if options.config else None
    baselines: dict[Path, Known] = {}
    results: list[Result] = []
    everything: dict[str, list[Finding]] = {}
    failures, code = [], 0

    files = dict.fromkeys(file for p in options.paths or [Path()] for file in find_schematics(p))
    for file in files:
        config = fixed or _config_for(file, options)
        if options.write_baseline:
            config = replace(config, baseline=None, show=Severity.INFO)
        known: Counter[str] | None = None
        if config.baseline:
            if config.baseline not in baselines:
                baselines[config.baseline] = read_baseline(config.baseline)
            known = baselines[config.baseline].get(_seen_from(config.baseline.parent, file))
        try:
            result = check_file(file, _seen_from(Path(), file), config, known)
        except SchematicError as error:
            failures.append(str(error))
            continue
        results.append(result)
        if options.write_baseline:
            everything[_seen_from(options.write_baseline.parent, file)] = result.findings
        limit, highest = config.fail_on, worst([result])
        if limit and highest and highest.rank <= limit.rank:
            code = FOUND

    if options.write_baseline and not failures:
        number = write_baseline(options.write_baseline, everything)
        print(f"Wrote {number} findings to {options.write_baseline}.")
        return 0
    if results:
        for file in options.output:
            file.write_text(
                _WRITERS[_BY_SUFFIX[file.suffix]](results), encoding="utf-8", newline="\n"
            )
        if options.format == "text":
            color, width = _has_color(), min(shutil.get_terminal_size((100, 24)).columns, 100)
            print(write_text(results, color, max(width, 50)), end="")
        else:
            print(_WRITERS[options.format](results), end="")
    for text in failures:
        print(f"kicad-lint: {text}", file=sys.stderr)
    return FAILED if failures else code


def _config_for(file: Path, options: argparse.Namespace) -> Config:
    found = find_config(file)
    return _with_options(load_config(found) if found else Config(), options)


def _with_options(config: Config, options: argparse.Namespace) -> Config:
    """The settings, changed by what the command line says."""
    if options.select or options.ignore:
        select = _split(options.select) or config.rules
        ignore = _split(options.ignore)
        config = replace(config, rules=choose_rules(select, ignore))
    if options.show:
        config = replace(config, show=Severity(options.show))
    if options.fail_on:
        config = replace(config, fail_on=parse_fail_on(options.fail_on))
    if options.baseline:
        config = replace(config, baseline=options.baseline)
    return config


def _split(lists: list[str] | None) -> list[str]:
    return [name.strip() for text in lists or [] for name in text.split(",") if name.strip()]


def _seen_from(folder: Path, file: Path) -> str:
    """The path of a file as seen from a folder, or the full path if it is somewhere else."""
    full, base = file.resolve(), folder.resolve()
    return full.relative_to(base).as_posix() if full.is_relative_to(base) else full.as_posix()


def _rule_list() -> str:
    width = max(map(len, RULES))
    return "".join(
        f"{rule.id:<{width}}  {rule.severity.value:<7}  {rule.title}\n" for rule in RULES.values()
    )


def _explanation(name: str) -> str:
    rule = RULES[name]
    return (
        f"{rule.id} ({rule.severity.value}): {rule.title}\n\n{rule.text}\n\n"
        "To switch it off for one part, give the symbol a field called kicad-lint with the text\n"
        f"    ignore {rule.id}\nTo switch it off for the project, write into kicad-lint.toml\n"
        f'    ignore = ["{rule.id}"]\n'
    )


def _use_utf8() -> None:
    """Without this, an ohm sign stops the program on many Windows computers."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


def _has_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return False
    return sys.platform != "win32" or _enable_colors_on_windows()


def _enable_colors_on_windows() -> bool:
    if sys.platform != "win32":
        return True
    import ctypes

    kernel = ctypes.windll.kernel32
    handle, mode = kernel.GetStdHandle(-11), ctypes.c_ulong()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    return bool(kernel.SetConsoleMode(handle, mode.value | 4))  # understand escape sequences
