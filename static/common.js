// Shared by the schedule and desiderata pages: dates, talking to the server, undo.

const $ = id => document.getElementById(id);
let state = null, selected = null;  // what the server last said; what's clicked (each page decides what that holds)

const pad = n => String(n).padStart(2, "0");
const fmt = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
const toDate = s => new Date(s.replace(" ", "T"));
const addMin = (s, m) => fmt(new Date(toDate(s).getTime() + m * 60000));
const clock12 = (h, m) => `${h % 12 || 12}${m ? ":" + pad(m) : ""}${h < 12 ? "am" : "pm"}`;
const hm = s => clock12(+s.slice(11, 13), +s.slice(14, 16));  // "2026-12-14 16:45" -> "4:45pm"
const day = s => toDate(s.slice(0, 10) + " 00:00").toLocaleDateString(undefined, { weekday: "short" });
const ink = hex => {  // dark text on light colors, white on dark ones
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  return 0.299 * r + 0.587 * g + 0.114 * b > 150 ? "#1d1f24" : "#ffffff";
};
const byStart = (a, b) => a.start < b.start ? -1 : 1;
const happening = () => state.entries.filter(e => e.start && e.happened).sort(byStart);
// The current event is the last one that began, until the next one does: when you leave for it. So there's always one, never a gap.
const currentEvent = () => happening().filter(e => e.started).pop();
const time = { hour: "numeric", minute: "2-digit", omitZeroMinute: true, meridiem: "short", hour12: true };

// Each column runs from 6am to 6am, so a late night stays in one piece: 1am on Tuesday is at the bottom of Monday.
const DAY_START = 6 * 60;
const hours = { slotMinTime: "06:00:00", slotMaxTime: "30:00:00", scrollTime: "07:00:00", scrollTimeReset: false };
const STEP = 5 * 60000;  // what's dragged lands on a multiple of this (snapDuration)
// Hold an event anywhere and it moves by as much as the pointer does. FullCalendar measures from the event's middle, and has no option for it.
const dragging = FullCalendar.globalPlugins.find(p => p.componentInteractions.length);
dragging.componentInteractions = dragging.componentInteractions.map(Interaction => class extends Interaction {
  static moves = !!Interaction.SELECTOR;  // the one for whole events, not edges or empty space
  constructor(settings) {
    super({ ...settings, useEventCenter: false });
    // An event at 3:07 would go to 3:12, 3:17...: it moves by whole steps. So where the pointer is counts as up to 4 minutes nearer to where it began.
    const hits = this.hitDragging, find = hits?.queryHitForOffset;
    if (find) hits.queryHitForOffset = (...at) => {
      const hit = find.apply(hits, at), from = hits.initialHit?.dateSpan.range.start, event = this.eventRange?.instance.range;
      if (!hit || !from || !event) return hit;  // where it begins, or empty space
      const { range } = hit.dateSpan, by = range.start - from;
      const edge = this.dragging.pointer.subjectEl.matches(".fc-event-resizer-end") ? event.end : event.start;
      const to = (by > 0 ? Math.floor : Math.ceil)((+edge + by) / STEP) * STEP;
      if (by) hit.dateSpan.range = { ...range, start: new Date(+from + to - edge) };
      return hit;
    };
  }
});
const column = s => addMin(s, -DAY_START);  // a time on the date whose column it's in

// ---- Operations. One at a time: until one finishes, the buttons are greyed out and other operations are ignored.

let busy = false, idle = Promise.resolve();  // idle: resolves when the operation that's running is done

// select: what's selected afterwards (left out: no change). accept: runs once the server has said yes, before drawing.
// say: the message. revert: undo a drag that was refused.
// The page's own render(before) draws the result.
async function run(path, body, { select, accept, say, revert } = {}) {
  if (busy) { if (revert) revert(); return; }
  let finished;
  busy = true;
  idle = new Promise(done => { finished = done; });
  const said = [$("message").textContent, $("message").className === "error"];
  document.body.classList.add("busy");
  const slow = setTimeout(() => message("Re-planning…"), 150);
  try {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json();
    if (!r.ok) throw Object.assign(new Error(typeof j.detail === "string" ? j.detail : r.statusText), { refused: true });
    const before = state;
    state = j;
    if (select !== undefined) selected = select;
    if (accept) accept();
    render(before);
    if (say) message(say(before));
    else if ($("message").textContent === "Re-planning…") message(...said);
  } catch (e) {
    if (revert) revert();
    message(e.message, true);
    if (!e.refused) reportError(e);  // a mistake in here: the browser's own way to say so
  } finally {
    clearTimeout(slow);
    busy = false;
    document.body.classList.remove("busy");
    finished();
  }
}

function message(text, error = false) {
  $("message").textContent = text;
  $("message").className = error ? "error" : "";
}

// "work +15 min. Moved swim to 6pm, call to 7:45pm."
function changes(before, none = "Nothing else moved.", after = state) {
  const old = new Map(before.entries.map(e => [e.id, e]));
  const where = e => (e.start.slice(0, 10) === state.now.slice(0, 10) ? "" : day(e.start) + " ") + hm(e.start);
  const moved = after.entries.filter(e => e.start && old.get(e.id)?.start && old.get(e.id).start !== e.start).sort(byStart);
  const said = [...new Set(moved.map(e => `${e.name} to ${where(e)}`))];  // two weeks are planned: say "swim to Tue 5pm" once
  return said.length ? `Moved ${said.slice(0, 4).join(", ")}${said.length > 4 ? ` and ${said.length - 4} more` : ""}.` : none;
}

function history_(which) {
  const label = state?.[which];
  if (label) run(`/api/${which}`, {}, { select: null, say: () => `${which === "undo" ? "Undid" : "Redid"}: ${label}.` });
}

document.addEventListener("keydown", ev => {
  if (document.querySelector("dialog[open]")) return;
  if (ev.target.matches("input") && ev.target.value !== ev.target.defaultValue) return;  // half-typed: let the field handle it
  if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "z") { ev.preventDefault(); history_(ev.shiftKey ? "redo" : "undo"); }
});

function renderCommon() {
  for (const [which, verb, keys] of [["undo", "Undo", "⌘Z"], ["redo", "Redo", "⇧⌘Z"]]) {
    $(which).disabled = !state[which];
    $(which).title = state[which] ? `${verb}: ${state[which]} (${keys})` : "";
  }
  const pending = name => state.desiderata.some(w => w.once && w.name === name);  // it can still come after its date
  const dropped = state.entries.filter(e => !e.start && (e.id.split("@")[1] >= state.now.slice(0, 10) || pending(e.name)));
  $("dropped").textContent = dropped.length ? "Couldn't fit: " + dropped.map(e => `${e.name} (${day(e.id.split("@")[1])})`).join(", ") : "";
}

// Back from another tab: it may have changed something.
document.addEventListener("visibilitychange", () => { if (!document.hidden && state) run("/api/state"); });
