// Loaded before the pages' own scripts. There's no server on the phone: whatever they fetch from /api is answered by worker.js.
// It also adds what only the phone needs: starting out, and copies of the files.

const phone = (() => {
  const worker = new Worker("worker.js", { type: "module" }), waiting = new Map();
  let last = 0, broken = null;
  worker.onmessage = ({ data: { id, ...reply } }) => { waiting.get(id)(reply); waiting.delete(id); };
  worker.onerror = () => {
    broken = { status: 500, body: { detail: "The planner couldn't start. Close this and open it again." } };
    for (const done of waiting.values()) done(broken);
  };

  const two = n => String(n).padStart(2, "0");
  const today = () => { const d = new Date(); return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`; };
  const now = () => { const d = new Date(); return `${today()} ${two(d.getHours())}:${two(d.getMinutes())}`; };

  // ask("/api/edit", {...}) -> { status, body }
  const ask = (path, body) => broken ? Promise.resolve(broken) : new Promise(done => {
    waiting.set(++last, done);
    worker.postMessage({ id: last, path, body, now: now() });
  });

  const network = window.fetch.bind(window);
  window.fetch = async (path, options) => {
    if (!String(path).startsWith("/api/")) return network(path, options);
    const { status, body } = await ask(path, options?.body && JSON.parse(options.body));
    if (status === 404 && path === "/api/state") welcome();
    return new Response(JSON.stringify(body), { status });
  };

  // ---- Copies. They're the same two files the Mac version uses.

  function choose() {  // -> [File, ...]
    return new Promise(done => {
      const input = Object.assign(document.createElement("input"), { type: "file", multiple: true });
      input.onchange = () => done([...input.files]);
      input.click();
    });
  }

  // Through the page's own run(), so it's drawn like any other change. Returns what's wrong, if anything is.
  async function open(files, say) {
    const texts = await Promise.all(files.map(f => f.text()));
    let refused = "";
    await run("/api/open", { files: texts }, { select: null, say: () => say, accept: () => { refused = null; } });
    if (refused === null) {
      navigator.storage?.persist?.();  // ask the browser not to clear it to make room
      return "";
    }
    return `${files.map(f => f.name).join(" and ")}: ${document.getElementById("message").textContent}`;
  }

  async function save() {
    const { status, body } = await ask("/api/files");
    if (status !== 200) return message(body.detail, true);
    const files = ["desiderata", "live"].map(name => new File([body[name]], `${name} ${today()}.toml`, { type: "text/plain" }));
    if (navigator.canShare?.({ files })) {
      return navigator.share({ files }).catch(e => { if (e.name !== "AbortError") message(`That copy couldn't be saved: ${e.message}`, true); });
    }
    for (const file of files) {
      const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(file), download: file.name });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    }
  }

  function welcome() {
    if (document.getElementById("welcome")) return;
    document.body.insertAdjacentHTML("beforeend", `<dialog id="welcome"><style>#status { visibility: hidden; }</style>
      <h2>No schedule here yet</h2>
      <p>It will be kept on this device only. Open your desiderata.toml, and live.toml if you have one, or look around with an invented week.</p>
      <p class="error" role="alert"></p>
      <button>Open my files</button> <button>Try an example week</button></dialog>`);
    const dialog = document.getElementById("welcome"), [mine, example] = dialog.querySelectorAll("button");
    const use = async files => {
      const wrong = await open(files, "");
      dialog.querySelector(".error").textContent = wrong;
      if (!wrong) dialog.remove();
    };
    mine.onclick = async () => use(await choose());
    example.onclick = async () => use([new File([await (await network("example.toml")).blob()], "example.toml")]);
    dialog.oncancel = e => e.preventDefault();  // there's nothing behind it
    dialog.showModal();
  }

  document.addEventListener("DOMContentLoaded", () => {
    const add = (label, title, onclick) =>
      document.getElementById("menu")?.append(Object.assign(document.createElement("button"), { textContent: label, title, onclick }));
    add("Save a copy", "Save both files somewhere else: deleting this from your phone deletes the schedule", save);
    add("Open a copy", "Replace what's here with files you saved (you can undo this)", async () => open(await choose(), "Opened your copy."));
  });

  // Keeps the app itself on the phone too, for when there's no signal (offline.js). Where the browser won't, all the rest still works.
  addEventListener("load", () => navigator.serviceWorker?.register("offline.js").catch(() => {}));

  return { ask, network };
})();
