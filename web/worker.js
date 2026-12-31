// Runs kicad-lint in the browser. The page sends files, this sends back the report.

import { loadPyodide } from "https://cdn.jsdelivr.net/npm/pyodide@314.0.8/pyodide.mjs";

const CHECK = `
import contextlib, io, os, shutil, zipfile
from pathlib import Path, PurePosixPath

WANTED = (".kicad_sch", ".kicad_pro", "kicad-lint.toml")
WORK, PAGE = Path("/work"), Path("/report.html")


def put(path, data):
    """Save one file. Of an archive, save the schematics and settings in it."""
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                if name.lower().endswith(WANTED):
                    put(name, archive.read(name))
        return
    parts = [part for part in PurePosixPath(path.replace("\\\\", "/")).parts if part not in ("/", "..")]
    target = WORK.joinpath(*parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def unpack(files):
    """Save the files and return the number of schematics that will be checked."""
    from kicad_lint.project import find_schematics

    os.chdir("/")
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir()
    for path, data in files:
        put(path, data)
    os.chdir(WORK)
    try:
        return len(find_schematics(Path()))
    except ValueError:
        return 0


def check(show):
    from kicad_lint.cli import main

    PAGE.unlink(missing_ok=True)
    printed, notes = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(notes):
        main([".", "--show", show, "--fail-on", "never", "-o", str(PAGE)])
    text = notes.getvalue().replace("kicad-lint: ", "").strip()
    return (PAGE.read_text(encoding="utf-8") if PAGE.exists() else None), text
`;

let ready = null;

async function start(wheel) {
  postMessage({ state: "Loading Python. That is about 6 MB, but only the first time…" });
  const python = await loadPyodide();
  const answer = await fetch(wheel);
  if (!answer.ok) throw new Error(`${wheel} is missing`);
  python.unpackArchive(await answer.arrayBuffer(), "wheel");
  python.runPython(CHECK);
  return python;
}

onmessage = async ({ data: { wheel, show, files } }) => {
  try {
    ready ??= start(wheel);
    const python = await ready;
    const given = python.toPy(files.map(({ path, data }) => [path, new Uint8Array(data)]));
    const number = python.globals.get("unpack")(given);
    if (!number) {
      postMessage({ trouble: "There is no .kicad_sch file in what you chose." });
      return;
    }
    postMessage({ state: number > 1 ? `Checking ${number} schematics…` : "Checking the schematic…" });
    const [page, notes] = python.globals.get("check")(show).toJs();
    postMessage(page ? { page, notes } : { trouble: notes });
  } catch (error) {
    ready = null;
    const text = String(error.message ?? error).trim();
    postMessage({ trouble: `Something went wrong: ${text.split("\n").pop()}` });
  }
};
