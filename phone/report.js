// "Report a problem": one file with what happened lately, for whoever looks into it. tests/explain.py reads it. Loaded only when it's asked for.
// It reads the storage itself, so it works when the planner doesn't.
import { get } from "idb-keyval";

const HTML = `<dialog id="report">
  <h2 tabindex="-1" autofocus style="outline: 0">Report a problem</h2>
  <textarea rows="4" aria-label="What went wrong" placeholder="What did you expect, and what happened instead?"
    style="box-sizing: border-box; width: 100%; padding: 8px; font: inherit; font-size: 16px"></textarea>
  <p>This makes a file with your schedule and your last changes in it, names and times too. Give it to Claude in a chat,
    <strong>never</strong> in a GitHub issue: those are public.</p>
  <p role="status"></p>
  <button>Share…</button> <button>Copy</button> <button>Close</button></dialog>`;

export async function report(at) {
  const screen = { page: location.pathname, width: innerWidth, height: innerHeight, text: document.body.innerText };  // before this covers it
  const { desiderata, live, simulated } = await get("state") ?? {}, steps = await get("log") ?? [];
  const errors = JSON.parse(localStorage.problems ?? "[]");
  document.body.insertAdjacentHTML("beforeend", HTML);
  const dialog = document.getElementById("report"), [share, copy, close] = dialog.querySelectorAll("button");
  const text = () => {  // a step on each line
    const wrong = dialog.querySelector("textarea").value;
    const head = JSON.stringify({ wrong, at, version: VERSION, browser: navigator.userAgent, screen, errors, simulated, desiderata, live }, null, 1);
    return `${head.slice(0, -2)},\n "steps": [\n${steps.map(s => JSON.stringify(s)).join(",\n")}\n]}\n`;
  };
  const doing = (action, done) => () => action().then(() => done, e => `That didn't work: ${e.message}`)
    .then(said => { dialog.querySelector("[role=status]").textContent = said; });
  share.onclick = doing(() => phone.give([new File([text()], `schedule report ${at.slice(0, 10)}.txt`, { type: "text/plain" })]), "");
  copy.onclick = doing(async () => navigator.clipboard.writeText(text()), "Copied. Paste it to Claude.");
  close.onclick = () => dialog.close();
  dialog.onclose = () => dialog.remove();
  dialog.showModal();
}
