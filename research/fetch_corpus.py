"""Download the schematic files of every board in ``corpus.csv`` from its original repository.

Only ``.kicad_sch`` and ``.kicad_pro`` files are fetched, at the pinned commit. Nothing is
redistributed with this project: every file comes from its author and keeps its licence.

Usage::

    python fetch_corpus.py [--dir ~/.cache/kicad-lint/corpus] [--jobs 8] [--split dev]

The command can be stopped and started again; finished repositories are skipped.
"""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).parent
DEFAULT_DIR = Path.home() / ".cache" / "kicad-lint" / "corpus"
PATTERNS = ("*.kicad_sch", "*.kicad_pro")
DONE = ".done"


def folder_name(repo: str) -> str:
    return repo.replace("/", "__")


def git(*args: str, cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    env = dict(
        os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_LFS_SKIP_SMUDGE="1"
    )
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def remove_tree(path: Path) -> None:
    def make_writable(function, target, _error):  # git marks its object files read-only
        os.chmod(target, stat.S_IWRITE)
        function(target)

    if path.exists():
        shutil.rmtree(path, onexc=make_writable) if sys.version_info >= (3, 12) else shutil.rmtree(
            path, onerror=make_writable
        )


def fetch(repo: str, commit: str, target: Path) -> str:
    """Fetch one repository. Returns "" on success or a short reason."""
    if (target / DONE).exists():
        return ""
    remove_tree(target)
    target.mkdir(parents=True)
    steps = (
        ("init", "-q"),
        ("config", "core.longpaths", "true"),
        ("config", "core.autocrlf", "false"),
        ("config", "core.protectNTFS", "false"),
        ("remote", "add", "origin", f"https://github.com/{repo}.git"),
        ("config", "remote.origin.promisor", "true"),
        ("config", "remote.origin.partialclonefilter", "blob:none"),
        ("fetch", "-q", "--depth", "1", "--filter=blob:none", "--no-tags", "origin", commit),
        ("sparse-checkout", "set", "--no-cone", *PATTERNS),
        ("checkout", "-q", "--detach", commit),
    )
    for step in steps:
        try:
            result = git(*step, cwd=target)
        except subprocess.TimeoutExpired:
            return f"{step[0]}: timed out"
        if result.returncode and not (step[0] == "checkout" and any(target.rglob("*.kicad_sch"))):
            lines = result.stderr.strip().splitlines()
            return f"{step[0]}: {lines[-1][:160] if lines else 'failed'}"
    remove_tree(target / ".git")
    (target / DONE).write_text(commit + "\n", encoding="utf-8")
    return ""


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    cli.add_argument("--jobs", type=int, default=8)
    cli.add_argument("--split", choices=("dev", "val", "test"))
    cli.add_argument("--limit", type=int)
    args = cli.parse_args()

    with (HERE / "corpus.csv").open(encoding="utf-8", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if args.split in (None, r["split"])]
    repos = sorted({(r["repo"], r["commit"]) for r in rows})[: args.limit]
    args.dir.mkdir(parents=True, exist_ok=True)

    started, failed = time.time(), []
    with ThreadPoolExecutor(args.jobs) as pool:
        jobs = {pool.submit(fetch, r, c, args.dir / folder_name(r)): r for r, c in repos}
        for count, job in enumerate(as_completed(jobs), 1):
            if reason := job.result():
                failed.append((jobs[job], reason))
            if count % 50 == 0 or count == len(repos):
                print(
                    f"{count}/{len(repos)} repositories, {len(failed)} failed, "
                    f"{time.time() - started:.0f} s",
                    flush=True,
                )
    for repo, reason in sorted(failed):
        print(f"failed: {repo}: {reason}")


if __name__ == "__main__":
    main()
