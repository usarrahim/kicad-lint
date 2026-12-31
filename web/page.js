// Collects the files of a project and shows the report. The check itself runs in worker.js.

const WANTED = /\.(kicad_sch|kicad_pro)$|(^|\/)kicad-lint\.toml$/i;
const MOST = 200 * 1024 * 1024;

const $ = (id) => document.getElementById(id);
let worker = null;
let page = "";

class Trouble extends Error {}

// --- Where the files come from ---

/** Files from a drop or a dialog as {path, data}. Everything but schematics and settings is left out. */
async function read(files) {
  const chosen = files.filter(({ path }) => WANTED.test(path) || /\.zip$/i.test(path));
  if (!chosen.length) throw new Trouble("There is no .kicad_sch file in what you chose.");
  if (chosen.reduce((sum, { file }) => sum + file.size, 0) > MOST)
    throw new Trouble("That is more than 200 MB. Choose the folder of one project.");
  return Promise.all(
    chosen.map(async ({ path, file }) => ({ path, data: await file.arrayBuffer() })),
  );
}

/** All files below a dropped folder. */
async function below(entry) {
  if (entry.isFile)
    return [
      {
        path: entry.fullPath.replace(/^\//, ""),
        file: await new Promise((done, fail) => entry.file(done, fail)),
      },
    ];
  if (/^(\.git|node_modules)$/.test(entry.name)) return [];
  const reader = entry.createReader();
  const found = [];
  for (;;) {
    // The browser hands out at most a hundred entries at a time.
    const some = await new Promise((done, fail) => reader.readEntries(done, fail));
    if (!some.length) break;
    found.push(...some);
  }
  return (await Promise.all(found.map(below))).flat();
}

/** The schematics of a public repository, straight from GitHub. */
async function fromGitHub(text) {
  const match = text
    .trim()
    .match(/^(?:(?:https?:\/\/)?(?:www\.)?github\.com\/)?([\w.-]+)\/([\w.-]+?)(?:\.git)?(?:\/(?:tree|blob)\/([^/?#]+)(?:\/([^?#]*))?)?\/?(?:[?#].*)?$/);
  if (!match) throw new Trouble("This does not look like a repository: https://github.com/owner/project");
  const [, owner, name, branch = "HEAD", part = ""] = match;
  const inside = decodeURIComponent(part).replace(/\/$/, "");
  const answer = await fetch(
    `https://api.github.com/repos/${owner}/${name}/git/trees/${branch}?recursive=1`,
  );
  if (answer.status === 404 || answer.status === 409)
    throw new Trouble("GitHub has no public repository with this name, or it is empty.");
  if (answer.status === 403 || answer.status === 429)
    throw new Trouble("GitHub allows only 60 requests an hour. Try again later, or drop the files.");
  if (!answer.ok) throw new Trouble(`GitHub answers with an error (${answer.status}).`);
  const wanted = (await answer.json()).tree.filter(
    ({ type, path }) =>
      type === "blob" && WANTED.test(path) && (!inside || `${path}/`.startsWith(`${inside}/`)),
  );
  if (!wanted.some(({ path }) => path.endsWith(".kicad_sch")))
    throw new Trouble("There is no .kicad_sch file in this repository.");
  if (wanted.reduce((sum, { size }) => sum + size, 0) > MOST || wanted.length > 1000)
    throw new Trouble("This repository is too large for the page. Paste the link of one folder.");
  const root = `https://raw.githubusercontent.com/${owner}/${name}/${branch}/`;
  const files = [];
  const next = async () => {
    for (let item = wanted.pop(); item; item = wanted.pop()) {
      const got = await fetch(root + item.path.split("/").map(encodeURIComponent).join("/"));
      if (!got.ok) throw new Trouble(`GitHub did not send ${item.path} (${got.status}).`);
      files.push({ path: item.path, data: await got.arrayBuffer() });
    }
  };
  await Promise.all(Array.from({ length: 8 }, next));
  return files;
}

// --- The check ---

/** Sends the files to Python and waits for the report. */
function check(files) {
  worker ??= new Worker("worker.js", { type: "module" });
  return new Promise((done, fail) => {
    worker.onmessage = ({ data }) => {
      if (data.state) say(data.state);
      else if (data.page) done(data);
      else fail(new Trouble(data.trouble));
    };
    worker.onerror = () => {
      worker = null;
      fail(new Trouble("Python could not be loaded. Is there a connection to cdn.jsdelivr.net?"));
    };
    const wheel = new URL(document.body.dataset.wheel, location.href).href;
    const show = $("notes").checked ? "info" : "warning";
    worker.postMessage({ wheel, show, files });
  });
}

function say(text) {
  $("state").textContent = text;
  $("state").hidden = !text;
}

let last = null; // the files on the screen, to check them again with other settings

/** Runs a check from the files to the report on the screen. */
async function run(name, collect) {
  const buttons = document.querySelectorAll("#choose button, #choose input");
  $("failure").hidden = true;
  buttons.forEach((button) => (button.disabled = true));
  try {
    say("Reading the files…");
    const files = await collect();
    last = { name, collect: async () => files };
    const { page: html, notes } = await check(files);
    page = html;
    $("title").textContent = name;
    $("about").textContent = notes;
    $("about").hidden = !notes;
    $("save").hidden = false;
    // Links in the report open in a new tab. The report itself has no scripts.
    $("report").removeAttribute("src");
    $("report").srcdoc = html.replace("<head>", '<head><base target="_blank">');
    $("result").scrollIntoView({ behavior: "smooth" });
  } catch (error) {
    $("failure").textContent =
      error instanceof Trouble ? error.message : `This did not work: ${error.message}`;
    $("failure").hidden = false;
  } finally {
    say("");
    buttons.forEach((button) => (button.disabled = false));
  }
}

function title(files) {
  const paths = files.map(({ path }) => path);
  const folder = paths[0]?.split("/")[0];
  if (paths.length > 1 && paths.every((path) => path.startsWith(`${folder}/`))) return folder;
  return paths.length === 1 ? paths[0] : `${paths.length} files`;
}

const fromFiles = (files) => files.length && run(title(files), () => read(files));

// --- The page ---

for (const button of document.querySelectorAll("[data-opens]"))
  button.addEventListener("click", () => $(button.dataset.opens).click());

for (const input of [$("files"), $("folder")])
  input.addEventListener("change", () => {
    const files = [...input.files].map((file) => ({
      path: file.webkitRelativePath || file.name,
      file,
    }));
    input.value = ""; // so that the same file can be chosen again
    fromFiles(files);
  });

$("choose").addEventListener("submit", (event) => {
  event.preventDefault();
  const link = $("link").value.trim();
  if (link) run(link.replace(/^(https?:\/\/)?(www\.)?github\.com\//, ""), () => fromGitHub(link));
  else $("link").focus();
});

$("notes").addEventListener("change", () => last && run(last.name, last.collect));

addEventListener("dragover", (event) => {
  event.preventDefault();
  $("drop").classList.add("over");
});
addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) $("drop").classList.remove("over");
});
addEventListener("drop", async (event) => {
  event.preventDefault();
  $("drop").classList.remove("over");
  if ($("link").disabled) return; // a check is running
  const entries = [...event.dataTransfer.items]
    .map((item) => item.webkitGetAsEntry?.())
    .filter(Boolean);
  fromFiles((await Promise.all(entries.map(below))).flat());
});

$("save").addEventListener("click", () => {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([page], { type: "text/html" }));
  link.download = "kicad-lint-report.html";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});

// The frame is as high as the report, so that there is only one scroll bar.
const watcher = new ResizeObserver(([{ target }]) => {
  $("report").style.height = `${Math.ceil(target.getBoundingClientRect().height) + 3}px`;
});
function fit() {
  watcher.disconnect();
  if ($("report").contentDocument?.body) watcher.observe($("report").contentDocument.body);
}
$("report").addEventListener("load", fit);
fit();

// A link can name a repository: ?repo=owner/project
const wish = new URLSearchParams(location.search).get("repo");
if (wish) {
  $("link").value = wish;
  $("choose").requestSubmit();
}
