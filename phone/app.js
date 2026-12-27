// server.py's operations in JavaScript, and copies of the files in and out: operate(state, path, body, { now, solver }) -> { state, status, body }.
// No files, no clock, no network. The state it's given is never changed: a refused operation hands the same one back.
//
//   state: { desiderata, live, backup: the text of each file (live and backup: null if there is none),
//            simulated: minutes or null, report: [...], undo: [...], redo: [...] }     It can be saved as JSON.
//   now:   the real clock, in minutes (plan.js: clock)
import { DAY, DAYS, Mistake, clock, dateOf, dayNumber, dayOf, dayText, expand, fmt, happened, kept, liveText, nameOf, normalize, thatDay,
         solve, turns } from "./plan.js";
import { add, change, parse, without } from "./text.js";

const HORIZON = 14;

class Refusal extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}
const refuse = (status, detail) => { throw new Refusal(status, detail); };
const orRefuse = (status, prefix, f) => {
  try { return f(); } catch (e) { throw e instanceof Mistake ? new Refusal(status, `${prefix}${e.message}`) : e; }
};

export const START = { desiderata: "", live: null, backup: null, simulated: null, report: [], undo: [], redo: [] };

export function operate(state, path, body, { now, solver }) {
  try {
    const operation = OPERATIONS[path] ?? refuse(404, "There's no such page.");
    if (!state.desiderata && path !== "/api/open") refuse(404, "There's no schedule here yet.");
    const app = { ...state, clock: now, solver };  // each operation puts new values in this copy
    const reply = operation(app, body ?? {}), { clock: _, solver: __, ...after } = app;
    return { state: after, status: 200, body: reply };
  } catch (e) {
    if (e instanceof Refusal) return { state, status: e.status, body: { detail: e.message } };
    throw e;
  }
}

// ---- The state

const currentNow = app => app.simulated ?? app.clock;  // the simulated time if one is set, else the real clock
const snapshot = app => ({ live: app.live ?? "", simulated: app.simulated, report: app.report });
const started = (e, now) => "start" in e && clock(e.start) <= now;

// Record a finished operation so it can be undone. One that changed nothing isn't recorded.
// desiderata: the file's [new text, old text], if the operation changed it.
function done(app, label, before, desiderata) {
  const after = snapshot(app);
  if (desiderata || before.live !== after.live || before.simulated !== after.simulated) {
    app.undo = [...app.undo, { label, before: desiderata ? { ...before, desiderata } : before }];
    app.redo = [];
  }
  return view(app);
}

// Undo or redo: swap the current state for the last one in app[from]. Nothing is re-solved.
function step(app, from, to) {
  if (!app[from].length) refuse(400, `Nothing to ${from}.`);
  const { label, before } = app[from].at(-1), here = snapshot(app);
  if (before.desiderata) {  // only operations that changed the file touch it, so a hand edit is never lost
    const [expected, restore] = before.desiderata;
    if (app.desiderata !== expected) refuse(409, `desiderata.toml was edited outside the app after “${label}”, so that can't be reversed here.`);
    app.desiderata = restore;
    here.desiderata = [restore, expected];
  }
  app[from] = app[from].slice(0, -1);
  app[to] = [...app[to], { label, before: here }];
  Object.assign(app, { live: before.live, simulated: before.simulated, report: before.report });
  return view(app);
}

function readDesiderata(app) {  // it's edited by hand too, so say what's wrong with it
  return orRefuse(400, "desiderata.toml can't be used: ", () => {
    try {
      const desiderata = parse(app.desiderata);
      if (!Array.isArray(desiderata.event)) throw new Mistake("'event' is missing or isn't something it knows");
      const odd = desiderata.event.find(e => String(e.name).includes("@"));
      if (odd) throw new Mistake(`“${odd.name}”: a name can't have an @`);
      expand(desiderata, 0, 6);  // any week
      turns(desiderata);
      return desiderata;
    } catch (e) {
      if (e instanceof Mistake) e.message += ".";
      throw e;
    }
  });
}

const readLive = app => orRefuse(400, "live.toml can't be read: ", () => app.live ? parse(app.live).entry ?? [] : []);

// Solve from now and write live.toml.
function resolve(app, live, now, desiderata = readDesiderata(app)) {
  const report = [];
  const entries = orRefuse(409, "", () => solve(desiderata, live, now, app.solver, { log: line => report.push(line.trim()) }));
  Object.assign(app, { live: liveText(entries, now), report });
}

// Plan the usual week again, from midnight, so what already started today is there too. One-offs still to come only
// ever get one chance, so they're kept, with where you moved or pinned them, and planned from now on.
function fresh(app) {
  const now = currentNow(app), live = readLive(app), pending = [];
  for (const e of readDesiderata(app).event.map(normalize)) {
    if (!e.once || over(e, live, now)) continue;
    const was = entryOf(e, live), yours = Object.fromEntries(["wanted_start", "wanted_end", "pinned"].filter(k => k in was).map(k => [k, was[k]]));
    if (!Object.keys(yours).length && (e.fixed || !("id" in was) && clock(e.when[0]) > now + HORIZON * DAY)) continue;  // its place is in the desiderata
    if (was.pinned && kept(was, now)) {
      pending.push(was);
    } else if (kept(was, now)) {  // under way
      pending.push({ ...was, not_before: fmt(clock(was.start) - e.before) });
    } else {
      const notBefore = was.not_before ?? "";
      pending.push({ id: idOf(e), unplaced: true, not_before: notBefore > fmt(now) ? notBefore : fmt(now), ...yours });
    }
  }
  resolve(app, pending, dayOf(now) * DAY);
}

// Days pass without edits: plan the ones that have come within reach, leaving what's planned as it is. This isn't an operation.
function extend(app) {
  const now = currentNow(app), live = readLive(app), desiderata = readDesiderata(app);
  const known = new Set(live.map(e => e.id)), today = dayOf(now);
  const due = o => now < o.ideal && o.ideal <= now + HORIZON * DAY;
  if (expand(desiderata, today, today + HORIZON).every(o => !due(o) || known.has(o.id))) return;
  const settled = live.map(e => "start" in e && happened(e) ? { ...e, pinned: true } : e);
  const plan = orRefuse(409, "", () => solve(desiderata, settled, now, app.solver));
  app.live = liveText([...live, ...plan.filter(e => !known.has(e.id))], now);
}

// ---- What the page sees

// The desiderata with every field filled in, durations in minutes, one-offs where they're wanted now.
const wants = (desiderata, live = []) => desiderata.event.map(ev => asMoved(normalize(ev), live)).map(e => ({
  name: e.name, when: e.when, minutes: e.dur, min_minutes: e.min, slide: e.slide, priority: e.fixed ? null : e.prio, fixed: e.fixed,
  before: e.before, after: e.after, gap: e.gap, once: e.once, follows: e.follows }));

const idOf = e => `${e.name}@${e.when[0].slice(0, 10)}`;  // of a one-off (normalized)
const entryOf = (e, live) => live.find(x => x.id === idOf(e)) ?? {};

// An event (normalized) as its card shows it. There's only one of a one-off, so that's when and how long it's wanted now.
function asMoved(e, live) {
  const entry = e.once ? entryOf(e, live) : {};
  if (!("wanted_start" in entry)) return e;
  const { dur, min } = thatDay({ ...e, fixed: false }, entry);
  return { ...e, when: [entry.wanted_start], dur, min, follows: null };
}

// Whether a one-off (normalized) is done with: it happened, it was cancelled, or there's no time left where it could.
function over(e, live, now) {
  const entry = entryOf(e, live);
  e = thatDay({ ...e, ideal: clock(e.when[0]) }, entry);
  if ("start" in entry && happened(entry)) return clock(entry.end) <= now;
  if (entry.cancelled) return true;
  return e.ideal + e.slide + e.dur <= now;
}

const isOver = (ev, live, now) => { const e = normalize(ev); return e.once && over(e, live, now); };

function view(app) {
  const now = currentNow(app), live = readLive(app), desiderata = readDesiderata(app);
  const days = live.map(e => dateOf(e.id)).sort();
  const ideal = new Map((days.length ? expand(desiderata, dayNumber(days[0]), dayNumber(days.at(-1))) : []).map(o => [o.id, o]));
  const entries = live.map(e => {
    const o = ideal.has(e.id) ? thatDay(ideal.get(e.id), e) : undefined;  // its `fixed` is for that day: one can be unpinned
    const item = { id: e.id, name: nameOf(e.id), happened: happened(e), pinned: e.pinned ?? false, fixed: o?.fixed ?? false };
    if ("start" in e) {
      const s = clock(e.start), t = clock(e.end);
      Object.assign(item, { start: e.start, end: e.end, started: s <= now, before: o?.before ?? 0, after: o?.after ?? 0 });
      if (o) Object.assign(item, { ideal: fmt(o.ideal), ideal_minutes: o.dur, changed: s !== o.ideal || t - s !== o.dur });
    }
    return item;
  });
  const planned = new Set(live.map(e => e.id));
  const current = { event: desiderata.event.filter(ev => !isOver(ev, live, now)) };
  for (const e of current.event.map(normalize)) {  // one-offs further ahead than the solver plans: show them where they're wanted
    if (!e.once || clock(e.when[0]) <= now) continue;
    const id = idOf(e);
    if (!planned.has(id)) {
      entries.push({ id, name: e.name, happened: true, pinned: false, fixed: e.fixed, started: false, start: e.when[0],
                     end: fmt(clock(e.when[0]) + e.dur), before: e.before, after: e.after, changed: false, unplanned: true });
    }
  }
  return { now: fmt(now), simulated: app.simulated !== null, entries, report: app.report, desiderata: wants(current, live),
           undo: app.undo.at(-1)?.label ?? null, redo: app.redo.at(-1)?.label ?? null };
}

// ---- What a request may say

const whole = (lo, hi) => v => Number.isInteger(v) && v >= lo && v <= hi;
const yesNo = v => typeof v === "boolean";
const optional = ok => v => v === undefined || v === null || ok(v);
const isTime = v => {
  if (typeof v !== "string" || !/^\d{4}-\d\d-\d\d \d\d:\d\d$/.test(v)) return false;
  try { clock(v); return true; } catch { return false; }  // there may be no such day
};
// Letters, marks, digits, signs and plain spaces, as in Python's isprintable. An id is name@date, so a name can't have an @.
const isName = v => typeof v === "string" && [...v].length >= 1 && [...v].length <= 40 && !/[@\p{C}\p{Zl}\p{Zp}]|(?! )\p{Zs}/u.test(v);

const EDIT = {
  id: v => typeof v === "string",
  start: optional(isTime),      // where a future entry is wanted instead, or when a started one really began
  end: optional(isTime),        // with start: its new end; alone: when a started entry ends or ended
  happened: optional(yesNo),    // false: it didn't happen, or do it later if it's coming up; true: it did, or it's on again
  cancelled: optional(yesNo),   // true: it's off, and isn't made up; happened: true reverses it
  pinned: optional(yesNo),      // true: it stays where it is, whatever else needs the time; false: the solver may move it
};
const WANT = {  // one [[event]] of desiderata.toml, durations in minutes
  name: isName, when: v => Array.isArray(v) && v.length > 0 && v.every(x => typeof x === "string"),
  minutes: whole(5, DAY), min_minutes: whole(5, Infinity), slide: whole(0, 14 * DAY), priority: v => v === null || whole(1, 100)(v),
  fixed: yesNo, before: whole(0, DAY), after: whole(0, DAY), gap: whole(0, 14 * DAY),
  follows: optional(v => typeof v === "string"),  // the id of what it comes after, as soon as possible; `when` is then worked out from that
};
const LIMITS = {
  name: "A name needs 1 to 40 characters, without @, line breaks or special spaces.",
  minutes: "A length must be between 5 minutes and 1 day.",
  min_minutes: "The shortest length must be at least 5 minutes.",
  slide: "It can move at most 14 days.",
  gap: "The time between sessions can be at most 14 days.",
  before: "Travel time can be at most 1 day.",
  after: "Travel time can be at most 1 day.",
  priority: "A priority is a number from 1 to 100.",
  when: "It needs at least one time.",
  ...Object.fromEntries(["start", "end", "now"].map(k => [k, "A time must look like “2026-12-15 14:00”."])),
};

// The request's own copy, with only the fields it may have.
function checked(body, shape) {
  const bad = Object.keys(shape).find(k => !shape[k](body[k]));
  if (bad) refuse(400, LIMITS[bad] ?? "That request can't be understood.");
  return Object.fromEntries(Object.keys(shape).map(k => [k, body[k] ?? null]));
}

function checkedChange(body) {  // name: which event, null to add one. event: what it should become, null to delete it
  const { name } = checked(body, { name: optional(v => typeof v === "string") });
  return { name, event: (body.event ?? null) && checked(body.event, WANT) };
}

// ---- Editing the schedule

function edit(app, body) {
  const req = checked(body, EDIT), live = readLive(app), now = currentNow(app), before = snapshot(app), name = nameOf(req.id);
  let e = live.find(x => x.id === req.id);
  if (!e) {  // a one-off further ahead than the solver plans has no entry until you change it
    const far = view(app).entries.find(x => x.id === req.id);
    if (far) live.push(e = { id: far.id, start: far.start, end: far.end });
  }
  if (!e || !("start" in e)) refuse(404, `${req.id} isn't on the schedule`);
  const neverMoves = readDesiderata(app).event.map(normalize).some(x => x.name === name && x.fixed);  // unless it's unpinned that day
  const begun = started(e, now), onAgain = () => { delete e.happened; delete e.cancelled; };
  let label;
  if (req.start !== null) {
    if (!begun && clock(req.start) < now) refuse(400, "Can't move something into the past.");
    if (clock(req.end ?? e.end) <= clock(req.start)) refuse(400, "It can't end before it starts.");
    Object.assign(e, { start: req.start, end: req.end ?? e.end });
    onAgain();
    const later = clock(req.start) > now;
    if (later) {  // maybe it was thought to have started, but hasn't yet
      Object.assign(e, { wanted_start: e.start, wanted_end: e.end });
      if (neverMoves && e.pinned !== false) e.pinned = true;  // what's pinned stays pinned where it's put
    }
    label = !begun ? `move ${name}` : later ? `${name} starts later` : `${name} began at another time`;
  } else if (req.end !== null) {
    if (!begun) refuse(400, "It hasn't started yet: drag it to move it instead.");
    if (clock(req.end) <= clock(e.start)) refuse(400, "It can't end before it starts.");
    const by = clock(req.end) - clock(e.end);
    label = `${name} ${by >= 0 ? "+" : "−"}${Math.abs(by)} min`;
    e.end = req.end;
  } else if (req.cancelled) {
    Object.assign(e, { happened: false, cancelled: true });
    label = `cancel ${name}`;
  } else if (req.happened === false) {  // didn't happen, or (coming up) do it later
    e.happened = false;
    delete e.cancelled;
    label = begun ? `${name} didn't happen` : `do ${name} later`;
  } else if (req.happened === true) {
    onAgain();
    label = begun ? `${name} happened` : `put ${name} back`;
  } else if (req.pinned !== null) {
    e.pinned = req.pinned;
    if (!req.pinned && !neverMoves) delete e.pinned;  // it isn't on other days either
    label = `${req.pinned ? "pin" : "unpin"} ${name}`;
  } else {
    refuse(400, "Nothing to change.");
  }
  resolve(app, live, now);
  return done(app, label, before);
}

// ---- Editing the desiderata

const duration = m =>  // 90 -> "1h30m"
  [[Math.floor(m / DAY), "d"], [Math.floor(m % DAY / 60), "h"], [m % 60, "m"]].filter(([n]) => n).map(([n, unit]) => n + unit).join("") || "0m";

// The fields to write for an event. What's at its default, or means nothing for a fixed event, is left out.
function toFields(w) {
  const fields = { name: w.name, when: w.when, minutes: duration(w.minutes) };
  const lengths = keys => { for (const k of keys) if (w[k]) fields[k] = duration(w[k]); };
  if (w.fixed) {
    fields.fixed = true;
  } else {
    fields.priority = w.priority;
    if (w.min_minutes < w.minutes) fields.min_minutes = duration(w.min_minutes);
    lengths(["slide", "gap"]);
    if (w.follows) fields.follows = w.follows;
  }
  lengths(["before", "after"]);
  return fields;
}

// A one-off is at one date and time, not yet past. As near as possible to a past time means as soon as possible.
// One that comes after another is wanted when that one is over.
function checkOnce(app, w, old, live, now) {
  let at = isTime(w.when[0]) ? clock(w.when[0]) : refuse(400, "The date and time must look like “2026-12-15 14:00”.");
  if (old && sameTime(old, w)) return;
  if (w.follows) {
    const first = view(app).entries.find(e => e.id === w.follows && e.happened && "start" in e);
    if (!first) refuse(400, `${w.follows.split("@")[0]} isn't on the schedule, so nothing can come after it.`);
    at = clock(first.end) + first.after + w.before;
    w.when = [fmt(at)];
  }
  if (at < now) {
    if (w.fixed) refuse(400, "That time has already passed.");
    w.when = [fmt(now)];
  }
  const id = `${w.name}@${w.when[0].slice(0, 10)}`;
  if (live.some(e => e.id === id && started(e, now))) refuse(400, `There was already a ${w.name} that day. Give this one another name.`);
}

const sameTime = (a, b) => String(a.when) === String(b.when) && a.fixed === b.fixed && a.follows === b.follows;

const HM = "([01]\\d|2[0-3]):[0-5]\\d";
const DATED = new RegExp(`^\\d{4}-\\d\\d-\\d\\d ${HM}$`), WEEKLY = new RegExp(`^(${DAYS.join("|")}|daily|weekdays|weekend) ${HM}$`);

function check(w, others) {
  if (others.includes(w.name)) refuse(400, `There's already an event called ${w.name}.`);
  if (!w.fixed && w.priority === null) refuse(400, "An event that can move needs a priority.");
  if (w.min_minutes > w.minutes) refuse(400, "Its shortest length can't be more than its length.");
  if (w.when.length === 1 && DATED.test(w.when[0])) return;  // a one-off: checkOnce
  if (w.follows) refuse(400, "Only something that happens once can come after another event.");
  if (!w.when.every(x => WEEKLY.test(x))) refuse(400, "Each time must look like “Mon 16:45”.");
  try {
    expand({ event: [toFields(w)] }, 0, 6);
  } catch {
    refuse(400, `${w.name} can only be on a day once. For a second one, add an event with another name.`);
  }
}

// Add, change or delete one event in desiderata.toml, leaving the rest of the file (and its comments) as it is, then re-plan.
function changeDesiderata(app, body) {
  const req = checkedChange(body), now = currentNow(app), before = snapshot(app), oldText = app.desiderata;
  let live = readLive(app), text = oldText, { event: events } = readDesiderata(app), label;
  const forget = name => live.filter(e => nameOf(e.id) !== name || started(e, now));  // but not what already happened
  if (req.name === null && req.event) {  // the name of a one-off that's over can be used again; live.toml keeps its record
    const i = events.findIndex(e => e.name === req.event.name && isOver(e, live, now));
    if (i >= 0) {
      text = orRefuse(400, "", () => without(text, i));
      events = events.filter((_, n) => n !== i);
    }
  }
  const names = events.map(e => e.name), i = names.indexOf(req.name);
  if (req.name !== null && i < 0) refuse(404, `There's no event called ${req.name}.`);
  if (!req.event) {
    if (req.name === null) refuse(400, "Nothing to delete.");
    if (names.length === 1) refuse(400, "Keep at least one event.");
    text = orRefuse(400, "", () => without(text, i));
    live = forget(req.name);
    label = `delete ${req.name}`;
  } else {
    check(req.event, names.filter(n => n !== req.name));
    const this_ = req.name === null ? null : { event: [events[i]] }, shown = this_ && wants(this_, live)[0];  // as its card showed it
    let old = shown;
    if (/^\d/.test(req.event.when[0])) {
      checkOnce(app, req.event, shown, live, now);
      const mine = this_ ? entryOf(normalize(events[i]), live) : {};
      if (shown && !sameTime(shown, req.event)) {
        // wanted at another time: forget where it was planned or moved to, and write down all the card says
        live = forget(req.name);
        old = wants(this_)[0];
      } else if (shown && shown.minutes !== req.event.minutes && !started(mine, now)) {
        for (const [a, b] of [["start", "end"], ["wanted_start", "wanted_end"]]) {  // it may be pinned, or its length its own
          if (a in mine) mine[b] = fmt(clock(mine[a]) + req.event.minutes);
        }
      }
    }
    const fields = toFields(req.event);
    if (!old) {
      text = add(text, fields);
      label = `add ${req.event.name}`;
    } else {
      const now_ = wants({ event: [fields] })[0], changed = Object.keys(now_).filter(k => String(now_[k]) !== String(old[k]));
      const updates = Object.fromEntries(changed.filter(k => k in fields).map(k => [k, fields[k]]));
      const both = changed.some(k => k === "fixed" || k === "min_minutes") ? ["min_minutes", "slide", "priority", "gap"] : [];  // they change which other fields apply
      for (const k of [...changed, ...both]) if (!(k in fields)) updates[k] = undefined;
      text = orRefuse(400, "", () => change(text, i, updates));
      events.forEach((e, n) => {  // what comes after it knows it by its id, so by its name and, if it's a one-off, its date
        if (!e.follows || nameOf(e.follows) !== old.name || (old.once && dateOf(e.follows) !== old.when[0].slice(0, 10))) return;
        const id = `${now_.name}@${now_.once ? now_.when[0].slice(0, 10) : dateOf(e.follows)}`;
        if (id !== e.follows) text = change(text, n, { follows: id });
      });
      if (now_.name !== old.name) live = renamed(live, old.name, now_.name);
      label = `${now_.name}: ${describe(shown, now_)}`;
    }
  }
  if (text === oldText && JSON.stringify(live) === JSON.stringify(readLive(app))) return view(app);
  const desiderata = parse(text);
  try {
    turns(desiderata);
  } catch {
    refuse(400, `${req.event.follows.split("@")[0]} already comes after ${req.event.name}.`);
  }
  resolve(app, live, now, desiderata);
  app.desiderata = text;
  return done(app, label, before, [text, oldText]);
}

function renamed(live, from, to) {  // same event, new name: its log and pins go with it
  const taken = new Set(live.map(e => e.id));
  return live.map(e => {
    if (nameOf(e.id) !== from) return e;
    const id = `${to}@${dateOf(e.id)}`;
    if (taken.has(id)) refuse(400, `There was another ${to} on ${dateOf(e.id)}. Give this one another name.`);
    return { ...e, id };
  });
}

const WORDS = { minutes: "length", min_minutes: "shortest", slide: "can move", priority: "priority", before: "travel before",
                after: "travel after", gap: "time apart" };

function describe(old, now) {  // "priority 60 → 80, length 1h → 1h30m"
  const said = [];
  if (now.name !== old.name) said.push(`renamed from ${old.name}`);
  if (now.follows && now.follows !== old.follows) said.push(`after ${now.follows.split("@")[0]}`);
  else if (String(now.when) !== String(old.when)) said.push("new time");
  if (now.fixed !== old.fixed) said.push(now.fixed ? "never moves" : "can move now");
  for (const [k, word] of Object.entries(WORDS)) {
    const follows = k === "min_minutes" && old[k] === old.minutes && now[k] === now.minutes;
    if (now[k] === old[k] || now.fixed !== old.fixed || follows) continue;
    const [a, b] = k === "priority" ? [old[k], now[k]] : [duration(old[k]), duration(now[k])];
    said.push(`${word} ${a} → ${b}`);
  }
  return said.join(", ") || "tidied";
}

// ---- Copies of the files

// Which of the two a file is, by what's in it: [[event]] or [[entry]]. Only as far as reading it goes: solving may still refuse it.
function kindOf(text) {
  const { event, entry } = parse(text);
  if (Array.isArray(event)) return "desiderata";
  if (!Array.isArray(entry)) throw new Mistake("it has no [[event]] or [[entry]] in it");
  for (const e of entry) {
    if (typeof e.id !== "string" || !/.@\d{4}-\d\d-\d\d$/.test(e.id)) throw new Mistake(`the id "${e.id}" isn't a name and a date`);
    if ("start" in e && !(clock(e.start) < clock(e.end))) throw new Mistake(`${e.id} ends before it starts`);
  }
  return "live";
}

// Use these files (one or both) in place of what's here. With both, the plan stays as it was saved; rules alone are planned from now.
function open(app, body) {
  const { files } = checked(body, { files: v => Array.isArray(v) && v.every(x => typeof x === "string") });
  if (!files.length) refuse(400, "There's no file to open.");
  const before = snapshot(app), old = app.desiderata, texts = {};
  for (const text of files) {
    const kind = orRefuse(400, "That isn't a schedule file: ", () => { try { return kindOf(text); } catch (e) { e.message += "."; throw e; } });
    if (kind in texts) refuse(400, `Those are two ${kind}.toml files. Open one of each at most.`);
    texts[kind] = text;
  }
  Object.assign(app, texts);
  if (!app.desiderata) refuse(400, "Open desiderata.toml too: that one has your rules.");
  const desiderata = readDesiderata(app);
  if (app.live === null) fresh(app);
  else if (!texts.live) resolve(app, readLive(app), currentNow(app), desiderata);
  else app.report = [];
  extend(app);
  if (!old) return view(app);  // the first one: there's nothing to go back to
  return done(app, "open a copy", before, app.desiderata === old ? undefined : [app.desiderata, old]);
}

// ---- Every request the page can make

const OPERATIONS = {
  __proto__: null,
  "/api/state"(app) {
    extend(app);
    return view(app);
  },
  "/api/edit": edit,
  "/api/desiderata": changeDesiderata,
  "/api/preview": (app, body) => changeDesiderata({ ...app }, body),  // on a copy that's thrown away
  // Only moves the line, and plans the days that come within reach. The next edit re-plans from the new now.
  "/api/now"(app, body) {
    const { now } = checked(body, { now: optional(isTime) }), before = snapshot(app);
    app.simulated = now === null ? null : clock(now);
    extend(app);
    return done(app, now === null ? "follow the clock" : "change current event", before);
  },
  "/api/undo": app => step(app, "undo", "redo"),
  "/api/redo": app => step(app, "redo", "undo"),
  "/api/files": app => ({ desiderata: app.desiderata, live: app.live ?? "" }),
  "/api/open": open,
  "/api/reset"(app) {  // start over from the desiderata. The old live file is kept as the backup
    const before = snapshot(app);
    if (app.live !== null) app.backup = app.live;
    fresh(app);
    return done(app, "start over", before);
  },
};
