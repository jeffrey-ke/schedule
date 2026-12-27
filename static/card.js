// The card that describes one event of desiderata.toml, and saving changes to it. Used by both pages.
// The page provides: current() (the event on the card), color(w), select(to), render(), anchor() (the element to
// put the card beside), follow(name, event) (what's selected after a save), and maybe onWrite(w) (the card was redrawn).

let draft = null;  // a new event, not saved until it has a name (or, for a one-off, until you press Add)
const editing = () => draft ? null : current()?.name;

document.body.insertAdjacentHTML("beforeend", `<form id="card" hidden autocomplete="off">
  <div id="top"><input id="name" type="text" placeholder="Name it to add it" aria-label="Name" maxlength="40"><button type="button" class="plain" id="close" aria-label="Close">×</button></div>
  <div id="every" hidden></div>
  <div id="sentence"></div>
  <div id="picker" hidden>
    <div id="ask"></div>
    <div id="whenPicker"><div id="slots"></div><button type="button" id="more">+ another time</button></div>
    <div id="oncePicker"><button type="button" id="onceNow">Now</button><select id="onceAfter" aria-label="After"></select><input id="onceDay" type="date" aria-label="Day"><input id="onceTime" type="time" aria-label="Time"><button type="button" data-kind="exact">Exactly then</button><button type="button" data-kind="near">As near as possible</button></div>
    <input id="priority" type="range" min="1" max="100" aria-label="Priority">
    <div id="answers"><span id="choices"></span><input id="typed" type="text"></div>
  </div>
  <div id="landing" aria-live="polite" hidden></div>
  <div id="foot">
    <button type="button" class="link" data-field="before" id="addTravel">Add travel time</button>
    <button type="button" class="link" data-field="gap" id="addGap">Keep sessions apart</button>
    <span class="spacer"></span>
    <button type="button" class="link" id="delete">Delete</button>
    <button type="button" id="addIt">Add</button>
  </div>
</form>

<dialog id="edge">
  <form method="dialog"><button value="shift"></button><button value="resize"></button></form>
</dialog>`);

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const FULL = { Mon: "Monday", Tue: "Tuesday", Wed: "Wednesday", Thu: "Thursday", Fri: "Friday", Sat: "Saturday", Sun: "Sunday" };
const SETS = { daily: DAYS, weekdays: DAYS.slice(0, 5), weekend: DAYS.slice(5) };

const RAMP = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"];
const FIXED = "#d9dce1";
function ramp(priority) {
  const x = Math.min(Math.max((priority - 1) / 99, 0), 1) * (RAMP.length - 1), i = Math.min(Math.floor(x), RAMP.length - 2);
  const part = (hex, k) => parseInt(hex.slice(k, k + 2), 16);
  return "#" + [1, 3, 5].map(k => Math.round(part(RAMP[i], k) + (part(RAMP[i + 1], k) - part(RAMP[i], k)) * (x - i)).toString(16).padStart(2, "0")).join("");
}

// ---- Durations and times: 90 <-> "1h30m", ["Mon 16:45", "Tue 16:45"] <-> [{ days: [Mon, Tue], at: "16:45" }]

const duration = m => [[Math.floor(m / 1440), "d"], [Math.floor(m % 1440 / 60), "h"], [m % 60, "m"]].map(([n, u]) => n ? n + u : "").join("") || "0m";
function toMinutes(text) {  // "1h30m", "1h 30", "1.5h", "45", "6d"
  const m = text.trim().toLowerCase().match(/^(?:([\d.]+)\s*d[a-z]*)?\s*(?:([\d.]+)\s*h[a-z]*)?\s*(?:(\d+)\s*(?:m[a-z]*)?)?$/);
  const total = m && Math.round((+m[1] || 0) * 1440 + (+m[2] || 0) * 60 + (+m[3] || 0));
  if (!m || !/\d/.test(text) || m.slice(1).some(x => x && Number.isNaN(+x))) throw new Error(`“${text}” isn't a length of time. Try 45m, 1h30m or 6d.`);
  return total;
}
function toSlots(when) {
  const slots = new Map();
  for (const w of when) {
    const [spec, at] = w.split(" ");
    slots.set(at, [...(slots.get(at) || []), ...(SETS[spec] || [spec])]);
  }
  return [...slots].map(([at, days]) => ({ at, days }));
}
function toWhen(slots) {
  return slots.flatMap(({ at, days }) => {
    const sorted = DAYS.filter(d => days.includes(d));
    const set = Object.keys(SETS).find(k => SETS[k].join() === sorted.join());
    return (set ? [set] : sorted).map(d => `${d} ${at}`);
  });
}

// ---- Dragging an edge: does the whole event shift by that much, or does it get shorter or longer?

// Returns the start and end chosen, or null if neither (Escape, or a click elsewhere).
async function shiftOrResize({ event: { start, end }, oldEvent: old, jsEvent }) {
  const { clientX, clientY } = jsEvent.changedTouches?.[0] ?? jsEvent;
  const by = (start - old.start) || (end - old.end), plus = d => new Date(+d + by);
  const shifted = +start !== +old.start ? { start, end: plus(old.end) } : { start: plus(old.start), end };
  const box = $("edge"), range = t => `${hm(fmt(t.start))} – ${hm(fmt(t.end))}`;
  const label = (value, verb, times) => {
    const b = box.querySelector(`[value=${value}]`), small = document.createElement("small");
    small.textContent = range(times);
    b.replaceChildren(verb, small);
  };
  label("shift", "Shift", shifted);
  label("resize", end - start < old.end - old.start ? "Shorten" : "Lengthen", { start, end });
  box.returnValue = "";
  box.showModal();
  const { width, height } = box.getBoundingClientRect();  // beside the pointer, on screen
  box.style.left = `${Math.max(8, Math.min(clientX + 12, innerWidth - width - 8))}px`;
  box.style.top = `${Math.max(8, Math.min(clientY - height / 2, innerHeight - height - 8))}px`;
  await new Promise(done => box.addEventListener("close", done, { once: true }));
  return { shift: shifted, resize: { start, end } }[box.returnValue] ?? null;
}
$("edge").onclick = ev => { if (ev.target === $("edge")) $("edge").close(""); };  // the backdrop, or the padding around the buttons

// ---- Saving. Every change is one operation: it's written to desiderata.toml, the schedule is re-planned, and undo reverses it.

let queue = Promise.resolve();  // form fields can change faster than a re-plan, so they wait their turn

// mutate changes a copy of the event, or throws with a reason not to.
function save(name, mutate, revert, add = false) {
  queue = queue.then(async () => {
    while (busy) await idle;
    const isDraft = draft && name === null;
    const old = isDraft ? draft : state.desiderata.find(w => w.name === name);
    if (!old) return;
    const event = structuredClone(old);
    try { mutate(event); } catch (e) { if (revert) revert(); fill(); return message(e.message, true); }
    if (isDraft) {
      draft = event;
      if (!event.name || (event.once && !add)) return render();
    }
    if (!isDraft && JSON.stringify(event) === JSON.stringify(old)) return revert ? revert() : fill();
    const was = JSON.stringify(state.desiderata);
    await run("/api/desiderata", { name, event }, {
      revert,
      accept: () => { if (isDraft) draft = null; if (event.once && isDraft) open_ = null; follow(name, event); },
      say: before => JSON.stringify(state.desiderata) === was ? "" : `${state.undo}. ${landed(event)}${changes(before, "")}`,
    });
    fill();  // a refused value goes back to what it was
    if (isDraft && !draft) place();
  });
}

function addDraft() {
  if ($("card").contains(document.activeElement)) document.activeElement.blur();  // takes in what was being typed
  save(null, w => { if (!w.name) throw new Error("Give it a name first."); }, undefined, true);
}

function setLength(w, m) {  // one that couldn't shrink still can't
  w.min_minutes = w.min_minutes === w.minutes ? m : Math.min(w.min_minutes, m);
  w.minutes = m;
}

function remove() {
  if (draft) return select(null);
  const name = editing();
  queue = queue.then(async () => {
    while (busy) await idle;
    await run("/api/desiderata", { name, event: null }, { select: null, say: before => `${state.undo}. ${changes(before, "")}` });
  });
}

// ---- The card: a sentence about the event. Clicking an underlined value opens the picker for that field.

let open_ = null;  // the field whose picker is open

// What each picker asks, and the usual answers in minutes. Anything else can be typed.
const PICKERS = {
  when: { ask: "When should it happen?" },
  priority: { ask: "Priority: higher ones are moved, shortened and dropped last" },
  once: { ask: "When?" },
  fixed: { ask: "When something else needs the time", choices: () => [[0, "It can move"], [1, "It never moves"]] },
  minutes: { ask: "How long is it?", choices: () => lengths([15, 30, 45, 60, 90, 120, 180]) },
  min_minutes: { ask: "How short can it get?", choices: w => [...lengths([15, 30, 45, 60, 90, 120, 180].filter(m => m < w.minutes)), [w.minutes, "Can't shrink"]] },
  slide: { ask: "How far can it move, earlier or later?", choices: () => [[0, "Not at all"], ...lengths([15, 60, 180, 1440, 4320, 8640])] },
  gap: { ask: "Least time from one start to the next", choices: () => [[0, "Any"], ...lengths([720, 1200, 1440, 2880])] },
  before: { ask: "Travel time before", choices: () => [[0, "None"], ...lengths([15, 30, 45, 60])] },
  after: { ask: "Travel time after", choices: () => [[0, "None"], ...lengths([15, 30, 45, 60])] },
};
const lengths = list => list.map(m => [m, words(m)]);

function words(m) {  // 45 -> "45 min", 90 -> "1h 30m", 8640 -> "6 days"
  for (const [size, one, many] of [[1440, "day", "days"], [60, "hour", "hours"], [1, "min", "min"]])
    if (m >= size && m % size === 0 && (size > 1 || m < 60)) return `${m / size} ${m === size ? one : many}`;
  return duration(m).replace(/([dh])(?=\d)/g, "$1 ");
}
const list = names => names.length < 2 ? names.join() : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
const dayWords = days => days.length === 7 ? "day" : days.join() === SETS.weekdays.join() ? "weekday" : list(DAYS.filter(d => days.includes(d)).map(d => days.length > 3 ? d : FULL[d]));

// The sentence, as paragraphs of plain words and [field, words] pairs.
function sentence(w) {
  return [...(w.once ? onceLines(w) : weeklyLines(w)),
    ...(w.before || w.after ? [["Travel takes ", ["before", w.before ? words(w.before) : "no time"], " before and ", ["after", w.after ? words(w.after) : "no time"], " after."]] : []),
    ...(w.fixed ? [] : [["Priority ", ["priority", `${w.priority}`], `${rank(w.priority)}.`]])];
}

const dateWords = s => toDate(s).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });

const isAfter = w => w.follows ? state.entries.find(e => e.id === w.follows && e.happened) : undefined;  // the one it comes after, unless that's off

function onceLines(w) {
  const [at] = w.when, first = isAfter(w), soon = first || at <= state.now, long = [", for ", ["minutes", words(w.minutes)], "."], when = [["once", dateWords(at)], " at ", ["once", hm(at)]];
  if (w.fixed) return [["Once, ", ["once", "exactly"], " on ", ...when, ...long], ["It never moves."]];
  const shrinks = w.min_minutes < w.minutes;
  const after = first ? [" after ", ["once", first.start ? `${first.name} on ${dateWords(first.start)}` : first.name]] : [];
  return [soon ? ["Once, ", ["once", "as soon as possible"], ...after, ...long] : ["Once, ", ["once", "as near as possible"], " to ", ...when, ...long],
    [soon ? "It can wait up to " : "It can move up to ", ["slide", words(w.slide)], soon ? ", " : " either way, ",
      shrinks ? "and can shrink to " : "but ", ["min_minutes", shrinks ? words(w.min_minutes) : "can't shrink"], "."]];
}

function weeklyLines(w) {
  const slots = toSlots(w.when);
  const lines = [["Every ", ...slots.flatMap(({ at, days }, i) => [
    i === 0 ? "" : i === slots.length - 1 ? " and " : ", ", ["when", dayWords(days)], " at ", ["when", hm("2000-01-03 " + at)]]),
    ", for ", ["minutes", words(w.minutes)], "."]];
  if (w.fixed) lines.push(["It ", ["fixed", "never moves"], "."]);
  else {
    const shrinks = w.min_minutes < w.minutes, shortest = ["min_minutes", shrinks ? words(w.min_minutes) : w.slide ? "can't shrink" : "shortened"];
    lines.push(w.slide
      ? ["It ", ["fixed", "can move"], " up to ", ["slide", words(w.slide)], " either way, ", shrinks ? "and can shrink to " : "but ", shortest, "."]
      : ["It ", ["fixed", "can be skipped"], ", but ", ["slide", "not moved"], shrinks ? ". It can shrink to " : " or ", shortest, "."]);
    if (w.gap) lines.push(["Sessions start at least ", ["gap", words(w.gap)], " apart."]);
  }
  return lines;
}

function rank(p) {  // ", below choir and above swim"
  const others = state.desiderata.filter(w => !w.fixed && w.name !== editing()).sort((a, b) => a.priority - b.priority);
  const below = others.filter(w => w.priority < p).pop(), above = others.find(w => w.priority > p), same = others.filter(w => w.priority === p);
  const parts = [above && `below ${above.name}`, same.length && `level with ${list(same.map(w => w.name))}`, below && `above ${below.name}`].filter(Boolean);
  return parts.length ? `, ${list(parts)}` : "";
}

function write(w) {
  if (window.onWrite) onWrite(w);
  $("card").style.background = color(w);
  $("card").style.color = ink(color(w));
  $("card").style.setProperty("--on", ink(color(w)));
  $("sentence").replaceChildren(...sentence(w).map(line => {
    const p = document.createElement("p");
    p.append(...line.map(part => {
      if (typeof part === "string") return part;
      const b = document.createElement("button");
      [b.type, b.dataset.field, b.textContent] = ["button", ...part];
      b.classList.toggle("open", part[0] === open_);
      return b;
    }));
    return p;
  }));
}

function fill() {
  const w = current(), opening = w && $("card").hidden;
  $("card").hidden = !w;
  if (!w) return;
  const typing = document.activeElement === $("name") && (!w.name || $("name").value !== $("name").defaultValue);
  if (!typing) $("name").value = $("name").defaultValue = w.name;
  write(w);
  $("every").hidden = w.once || !$("ops");  // the Desiderata page is about every week anyway
  $("every").textContent = `This changes every ${w.name}. To change only this one, drag it or pin it.`;
  $("addTravel").hidden = w.before || w.after;
  $("addGap").hidden = w.fixed || w.gap || w.once;
  $("delete").textContent = draft ? "Discard" : "Delete";
  $("addIt").hidden = !draft?.once;
  if (w.fixed && ["priority", "slide", "min_minutes", "gap"].includes(open_)) open_ = null;
  $("picker").hidden = !open_;
  if (open_) fillPicker(w);
  if (opening) place();
  keepOnScreen();
}

function fillPicker(w) {
  const { ask, choices } = PICKERS[open_];
  $("ask").textContent = ask;
  $("whenPicker").hidden = open_ !== "when";
  $("priority").hidden = open_ !== "priority";
  $("oncePicker").hidden = open_ !== "once";
  $("answers").hidden = !choices;
  if (open_ === "priority") $("priority").value = w.priority;
  if (open_ === "once") for (const [id, value] of [["onceDay", w.when[0].slice(0, 10)], ["onceTime", w.when[0].slice(11)]])
    if (document.activeElement !== $(id)) $(id).value = $(id).defaultValue = value;
  const kind = w.fixed ? "exact" : isAfter(w) ? "after" : "near";
  $("onceNow").disabled = w.when[0] <= state.now && !w.follows;
  if (open_ === "once") fillAfter(w);
  for (const b of document.querySelectorAll("[data-kind]")) b.classList.toggle("on", b.dataset.kind === kind);
  const slots = w.once ? [] : toSlots(w.when);
  if (open_ === "when" && JSON.stringify(slots) !== JSON.stringify(readSlots())) {
    $("slots").replaceChildren();
    slots.forEach(addSlot);
  }
  if (!choices) return;
  $("choices").replaceChildren(...choices(w).map(([value, text]) => {
    const b = document.createElement("button");
    [b.type, b.textContent, b.dataset.value] = ["button", text, value];
    b.classList.toggle("on", +w[open_] === value);
    return b;
  }));
  $("typed").hidden = open_ === "fixed";
  if ($("typed").dataset.for === open_ && $("typed").value !== $("typed").defaultValue) return;  // being typed: a re-plan that just finished mustn't wipe it
  $("typed").dataset.for = open_;
  $("typed").value = $("typed").defaultValue = duration(w[open_]);
}

function fillAfter(w) {  // what it can come after: everything that isn't over yet, day by day
  const box = $("onceAfter");
  if (document.activeElement === box) return;  // its list may be open
  const days = new Map(), others = state.entries.filter(e => e.happened && e.start && (e.end > state.now || e.id === w.follows) && e.name !== editing());
  for (const e of others.sort((a, b) => a.start < b.start ? -1 : 1)) {
    const date = dateWords(column(e.start));
    if (!days.has(date)) days.set(date, Object.assign(document.createElement("optgroup"), { label: date }));
    days.get(date).append(new Option(`${e.name}, ${hm(e.start)}`, e.id));
  }
  const none = Object.assign(new Option("After…", ""), { hidden: true, disabled: true });  // an iPhone lists hidden ones
  box.replaceChildren(none, ...days.values());
  box.value = isAfter(w)?.start ? w.follows : "";
  box.classList.toggle("on", !!isAfter(w));
}

function setField(w, field, value) {
  if (field === "minutes") setLength(w, value);
  else if (field !== "fixed") w[field] = value;
  else if (w.fixed !== !!value)
    Object.assign(w, value ? { fixed: true, priority: null, slide: 0, gap: 0, min_minutes: w.minutes } : { fixed: false, priority: 50, slide: 60 });
}

const NEAR = { fixed: false, priority: 50, slide: 7 * 1440 };  // as near as possible, within a week

function setKind(w, kind) {  // exact: at that time, whatever else is there. near: the solver finds the closest time.
  w.follows = null;
  if (kind === "exact") Object.assign(w, { fixed: true, priority: null, slide: 0, gap: 0, min_minutes: w.minutes });
  else if (w.fixed) Object.assign(w, NEAR);
}

// The next one of that name, or the one that began last: a new event can start this very minute.
const comingUp = (name, { entries } = state) => entries.find(e => e.name === name && e.happened && !e.started) || entries.findLast(e => e.name === name && e.happened);

// "It's Monday, Dec 14 at 6:45pm." for a one-off, which the solver may have put somewhere else than asked
function landed(w, after = state) {
  if (!w.once || w.fixed) return "";
  const e = comingUp(w.name, after);
  return e?.start ? `It's ${dateWords(e.start)} at ${hm(e.start)}. ` : "There's no room for it: try a higher priority, or let it move further. ";
}

const dropTyped = () => { $("typed").value = $("typed").defaultValue; };

function openPicker(field) {
  if ($("card").contains(document.activeElement)) document.activeElement.blur();  // saves what was being typed
  dropTyped();
  open_ = field;
  fill();
  $("picker").scrollIntoView({ block: "nearest" });  // the card can be too short for it on a phone
}

const aside = on => () => document.querySelectorAll("#card, #ops").forEach(e => e.classList.toggle("aside", on));
const stepAside = { eventDragStart: aside(true), eventDragStop: aside(false) };  // so an event can be dropped behind them

function keepOnScreen() {  // the card grows with its contents. It stays below what's above the calendar, and scrolls if that's too little room
  const highest = $("cal").getBoundingClientRect().top;
  $("card").style.maxHeight = `${innerHeight - highest - 8}px`;
  const { top, height } = $("card").getBoundingClientRect();
  $("card").style.top = `${Math.max(highest, Math.min(top, innerHeight - height - 8))}px`;
}

// One line of day buttons and a time.
function addSlot({ at, days }) {
  const row = document.createElement("div");
  row.className = "slot";
  row.innerHTML = `<span class="days">${DAYS.map(d => `<button type="button" data-day="${d}" title="${d}" class="${days.includes(d) ? "on" : ""}">${d[0]}</button>`).join("")}</span><input type="time">`;
  const input = row.querySelector("input");
  input.value = input.defaultValue = at;
  input.onblur = () => { if (!input.value) input.value = input.defaultValue; if (input.value !== input.defaultValue) saveSlots(); };
  row.onclick = ev => {
    const b = ev.target.closest("button");
    if (!b) return;
    const on = b.classList.toggle("on");
    if (on) for (const other of $("slots").querySelectorAll(`[data-day=${b.dataset.day}]`)) if (other !== b) other.classList.remove("on");  // once a day
    saveSlots();
  };
  $("slots").append(row);
}
const readSlots = () => [...$("slots").children].map(row => ({
  at: row.querySelector("input").value, days: [...row.querySelectorAll(".on")].map(b => b.dataset.day) }));

function saveSlots() {
  const slots = readSlots().filter(s => s.days.length);
  save(editing(), w => {
    if (!slots.length) throw new Error("It needs at least one day. To remove it, use Delete.");
    w.when = toWhen(slots);
  });
}

// Beside the event, on whichever side has room.
function place() {
  const el = current() && anchor();
  if (!el) return;
  const box = el.getBoundingClientRect(), card = $("card").getBoundingClientRect();
  const right = box.right + 12, fits = right + card.width < innerWidth - 8;
  $("card").style.left = `${fits ? right : Math.max(8, box.left - card.width - 12)}px`;
  $("card").style.top = `${Math.max(box.top, $("cal").getBoundingClientRect().top)}px`;
  keepOnScreen();
  uncover();
}

$("card").onsubmit = ev => { ev.preventDefault(); };
$("card").addEventListener("keydown", ev => {
  if (ev.key !== "Enter" || !ev.target.matches("input")) return;
  ev.preventDefault();
  if (ev.target.id === "typed") openPicker(null);
  else if (draft?.once) addDraft();
  else ev.target.blur();
});
$("name").onchange = () => { const v = $("name").value.trim(); save(editing(), w => { if (!v && !draft) throw new Error("It needs a name."); w.name = v; }); };
$("typed").onclick = () => $("typed").select();  // what you type replaces it
$("typed").onchange = () => { const text = $("typed").value, field = open_; dropTyped(); save(editing(), w => setField(w, field, toMinutes(text))); };
$("priority").oninput = () => write({ ...current(), priority: +$("priority").value });
$("priority").onchange = () => { const p = +$("priority").value; save(editing(), w => { w.priority = p; }); };

// Pressing a value or an answer doesn't take the focus, so a half-typed length can't redraw the card before the click lands.
$("card").addEventListener("mousedown", ev => { if (ev.target.closest("[data-field], [data-value], [data-kind], #addIt")) ev.preventDefault(); });
$("card").addEventListener("click", ev => {
  const b = ev.target.closest("[data-field], [data-value]");
  if (!b) return;
  if (b.dataset.field) return openPicker(b.dataset.field === open_ ? null : b.dataset.field);
  const field = open_, value = +b.dataset.value;
  dropTyped();  // the answer wins over anything half-typed
  save(editing(), w => setField(w, field, value));
  openPicker(null);
});
$("more").onclick = () => {  // an hour after the last one: rows at the same time are one row
  const [h, m] = readSlots().at(-1).at.split(":");
  addSlot({ at: `${pad((+h + 1) % 24)}:${m}`, days: [] });
  keepOnScreen();
};
const typedOnce = () => $("onceDay").value && $("onceTime").value ? [`${$("onceDay").value} ${$("onceTime").value}`] : null;
for (const id of ["onceDay", "onceTime"]) $(id).onblur = () => {
  const when = typedOnce();
  if (!when) return fill();
  if ($(id).value !== $(id).defaultValue) save(editing(), w => { w.when = when; w.follows = null; });
};
$("onceNow").onclick = () => {
  document.activeElement.blur();
  save(editing(), w => { w.when = [state.now]; w.follows = null; });
};
$("onceAfter").onchange = () => {
  const { value } = $("onceAfter");
  $("onceAfter").blur();
  save(editing(), w => { if (w.fixed) setKind(w, "near"); w.follows = value; });
};
$("oncePicker").onclick = ev => {
  const kind = ev.target.dataset.kind;
  if (!kind) return;
  document.activeElement.blur();  // takes in a date being typed
  save(editing(), w => setKind(w, kind));
};
$("delete").onclick = remove;
$("addIt").onclick = addDraft;
$("close").onclick = () => select(null);

document.addEventListener("keydown", ev => { 
  if (ev.key !== "Escape" || document.querySelector("dialog[open]")) return;
  if (!open_) return select(null);
  dropTyped();
  openPicker(null);
});
let justDrew = false;
function drew() {  // the click that ends a drag over empty space must not close the card it opened
  justDrew = true;
  setTimeout(() => justDrew = false, 50);
}
document.addEventListener("click", ev => {
  if ((selected || draft) && !justDrew && ev.target.isConnected && !ev.target.closest(".fc-event:not(.fc-bg-event), #card, #ops, #bar, #line, .fc-toolbar, dialog")) select(null);
});
