// solve.py in JavaScript: live' = solve(desiderata, live, now). The rules are explained there; this follows it line by line.
// Times are local wall-clock minutes since EPOCH, a Monday. Days are days since then.
import { CpModel, LinearExpr } from "cpsat-js/portable";

export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const SETS = { __proto__: null, daily: DAYS, weekdays: DAYS.slice(0, 5), weekend: DAYS.slice(5) };
const EPOCH = Date.UTC(2000, 0, 3);
export const DAY = 1440;
const DROP = 20000;  // dropping costs priority x DROP, more than any move of up to two weeks
const MAX = 2n ** 63n - 1n;

export class Mistake extends Error {}  // something in the user's own files or request, said so that they can fix it

export function minutes(s) {  // "1h30m", "6d", 45
  if (Number.isInteger(s)) return s;
  if (typeof s !== "string") throw new Mistake(`${JSON.stringify(s)} isn't a length like "1h30m"`);
  let total = 0, num = "";
  for (const ch of s) {
    if (/\d/.test(ch)) { num += ch; continue; }
    const unit = { m: 1, h: 60, d: DAY }[ch];
    if (!unit || !num) throw new Mistake(`"${s}" isn't a length like "1h30m"`);
    total += +num * unit;
    num = "";
  }
  return total + +num;  // "1h30", "45"
}

export function clock(s) {  // "2026-12-14 16:45" -> minutes since EPOCH
  const m = /^(\d{4})-(\d\d)-(\d\d)(?:[ T](\d\d):(\d\d)(?::\d\d)?)?$/.exec(s);
  if (m) {
    const [y, month, d, h, min] = m.slice(1).map(x => +(x ?? 0));
    const t = (Date.UTC(y, month - 1, d, h, min) - EPOCH) / 60000;
    if (fmt(t) === `${m[1]}-${m[2]}-${m[3]} ${m[4] ?? "00"}:${m[5] ?? "00"}`) return t;  // else there's no such day or time
  }
  throw new Mistake(`"${s}" isn't a date and time like "2026-12-14 16:45"`);
}

export const fmt = t => new Date(EPOCH + t * 60000).toISOString().slice(0, 16).replace("T", " ");
export const dayOf = t => Math.floor(t / DAY);
export const dayText = day => fmt(day * DAY).slice(0, 10);
export const dayNumber = text => clock(text) / DAY;  // "2026-12-14" -> days since EPOCH
const weekday = day => DAYS[((day % 7) + 7) % 7];

export const nameOf = id => id.slice(0, id.lastIndexOf("@"));
export const dateOf = id => id.slice(id.lastIndexOf("@") + 1);
export const happened = e => e.happened ?? true;

export function normalize(ev) {
  for (const key of ["name", "when", "minutes"]) if (!(key in ev)) throw new Mistake(`'${key}' is missing or isn't something it knows`);
  if (typeof ev.name !== "string") throw new Mistake("a name has to be in quotes");
  if (!Array.isArray(ev.when) || !ev.when.length || !ev.when.every(w => typeof w === "string")) {
    throw new Mistake(`${ev.name}: "when" has to be a list like ["Mon 16:45"]`);
  }
  if (!Number.isInteger(ev.priority ?? 0)) throw new Mistake(`${ev.name}: a priority is a whole number`);
  const dur = minutes(ev.minutes), length = (key, otherwise = 0) => key in ev ? minutes(ev[key]) : otherwise;
  return {
    name: ev.name, when: ev.when, dur, min: length("min_minutes", dur), slide: length("slide"),
    prio: ev.priority ?? (ev.fixed ? 1000 : 0), fixed: ev.fixed ?? false,
    before: length("before"), after: length("after"), gap: length("gap"),
    once: /^\d/.test(ev.when[0]),  // a one-off: `when` is a date, ["2026-12-15 14:00"], not a day of the week
    follows: /^\d/.test(ev.when[0]) && !ev.fixed ? ev.follows ?? null : null,  // the entry it comes after
  };
}

// The id of each event that comes after another -> how many it comes after, one after the other.
export function turns(desiderata) {
  const after = new Map(desiderata.event.map(normalize).filter(e => e.follows).map(e => [`${e.name}@${e.when[0].slice(0, 10)}`, e.follows]));
  const count = (id, seen = []) => {
    if (seen.includes(id)) throw new Mistake(`“${nameOf(id)}” comes after itself`);
    return after.has(id) ? 1 + count(after.get(id), [...seen, id]) : 0;
  };
  return new Map([...after.keys()].map(id => [id, count(id)]));
}

// One occurrence per (event, date) for the days first..last.
export function expand(desiderata, first, last) {
  const occs = new Map(), events = desiderata.event.map(normalize).map(ev => [ev, ev.when.map(w => {
    const parts = w.trim().split(/\s+/);
    if (parts.length !== 2) throw new Mistake(`${ev.name}: "${w}" isn't a time like "Mon 16:45"`);
    return parts;
  })]);
  for (let day = first; day <= last; day++) {
    const date = dayText(day);
    for (const [ev, when] of events) {
      for (const [spec, hm] of when) {
        if (!(SETS[spec] ?? [spec]).includes(weekday(day)) && spec !== date) continue;
        const id = `${ev.name}@${date}`;
        if (occs.has(id)) throw new Mistake(`two '${ev.name}' on ${date}: give the second one another name`);
        occs.set(id, { ...ev, id, ideal: clock(`${date} ${hm}`) });
      }
    }
  }
  return [...occs.values()];
}

// From leaving for an entry to being back. events: the desiderata's, normalized, by name.
function travel(e, events) {
  const o = events.get(nameOf(e.id)) ?? { before: 0, after: 0 };
  return [clock(e.start) - o.before, clock(e.end) + o.after];
}

// The ids of the entries that have begun. You're on your way to one from when you leave for it, unless something that
// started earlier ran into that: then you haven't left.
export function begun(desiderata, live, now) {
  const events = new Map(desiderata.event.map(normalize).map(e => [e.name, e]));
  const planned = live.filter(e => "start" in e), started = planned.filter(e => clock(e.start) <= now);
  const back = Math.max(0, ...started.filter(happened).map(e => travel(e, events)[1]));
  const onTheWay = e => { const [leave] = travel(e, events); return happened(e) && back <= leave && leave <= now; };
  return new Set([...started, ...planned.filter(onTheWay)].map(e => e.id));
}

// Whether the solver has no say in this entry: it has begun (see above), or you pinned it.
export const kept = (e, underWay) => "start" in e && happened(e) && (underWay.has(e.id) || (e.pinned ?? false));

const LOOSE = 3 * 60;  // how far an event that never moves can, on a day it's unpinned

// What's wanted of an occurrence, given its entry: that day it may be unpinned, or wanted where you dragged it.
export function thatDay(o, e = {}) {
  if (o.fixed && e.pinned === false) o = { ...o, fixed: false, slide: LOOSE, min: o.dur };
  if (!o.fixed && "wanted_start" in e) {
    const ideal = clock(e.wanted_start), dur = clock(e.wanted_end) - ideal;
    o = { ...o, ideal, dur, min: o.min < o.dur ? Math.min(o.min, dur) : dur, follows: null };
  }
  return o;
}

// A line of the plan. It keeps what you decided for that day (thatDay), and one that was missed or skipped remembers it, so that
// no later solve puts it back there.
function entry(o, e = {}, notBefore, where) {
  const keep = Object.fromEntries(Object.entries(e).filter(([k, v]) => k === "wanted_start" || k === "wanted_end" || (k === "pinned" && v === false)));
  return { id: o.id, ...where, ...keep, ...(notBefore ? { not_before: notBefore } : {}) };
}

// Sums in the order of their variables, as Python's are, so that the solver gets the same problem to the letter.
const sum = parts => {
  const total = parts.reduce((a, b) => a.plus(b), LinearExpr.fromConstant(0));
  return new LinearExpr(new Map([...total.terms].sort(([a], [b]) => a - b)), total.offset);
};
const times = (variable, n) => variable.times(n);

// solver: from solver.js. log gets a line for each event moved, shortened or dropped.
export function solve(desiderata, live, now, solver, { horizonDays = 14, log = () => {} } = {}) {
  const m = new CpModel(), interval = (lo, size) => m.newIntervalVar(lo, size, lo + size, "");
  const optional = (start, size, on) => m.newOptionalIntervalVar(start, size, typeof start === "number" ? start + size : start.plus(size), on, "");
  const atLeast = (expr, bound, on) => m.addLinearConstraint(sum([expr]), bound, MAX).onlyEnforceIf(on);
  const prev = new Map(live.map(e => [e.id, e])), underWay = begun(desiderata, live, now);
  const footprints = [], blocked = [], gaps = new Map(), keptStarts = new Map(), cost = [], stay = [], placed = [], out = [];
  const also = (map, key, value) => map.set(key, [...(map.get(key) ?? []), value]);
  const horizonEnd = now + horizonDays * DAY;

  // Look back far enough to see anything that still matters now, and past the horizon far enough to see what's there.
  const events = new Map(desiderata.event.map(normalize).map(e => [e.name, e]));
  const reach = Math.max(...desiderata.event.map(normalize).map(e => Math.max(e.slide, e.gap, e.before + e.dur + e.after)));
  const today = dayOf(now), pad = Math.ceil(reach / DAY);
  const stillToCome = t => t !== undefined && clock(t) > now;
  const postponed = live.filter(e => !kept(e, underWay) && (stillToCome(e.start) || stillToCome(e.wanted_start))).map(e => dayNumber(dateOf(e.id)));
  const ahead = live.filter(e => !kept(e, underWay)).flatMap(e => [dateOf(e.id), e.wanted_start?.slice(0, 10)]).filter(Boolean);
  const turn = turns(desiderata), followed = new Set([...events.values()].map(e => e.follows).filter(Boolean));
  ahead.push(...[...turn.keys(), ...followed].map(dateOf));
  const last = Math.max(today + horizonDays, ...ahead.map(dayNumber)) + pad;
  const occs = expand(desiderata, Math.min(...postponed, today - pad), last).map(o => thatDay(o, prev.get(o.id)))
    .sort((a, b) => (turn.get(a.id) ?? 0) - (turn.get(b.id) ?? 0));  // what comes after another one, after it

  // What has begun, what's pinned, and one-offs at a set time stay where they are. An event that never moves gives up only the
  // time they take; it's dropped if one covers it all.
  const cuts = live.filter(e => kept(e, underWay)).map(e => travel(e, events));
  // What others can come after: when it's over, travel included (as wanted, as planned, the latest), and whether it's on.
  const ends = new Map(), isOver = (id, t, on) => ends.set(id, { wanted: t, over: t, latest: t, on });
  for (const e of live) if (kept(e, underWay)) isOver(e.id, travel(e, events)[1]);
  for (const o of occs) {
    const was = prev.get(o.id) ?? {};
    if (o.once && o.fixed && happened(was) && !kept(was, underWay)) cuts.push([o.ideal - o.before, o.ideal + o.dur + o.after]);
  }
  const cutShort = (o, s, t) => {
    const hits = cuts.filter(([lo, hi]) => lo < t + o.after && s - o.before < hi);
    return hits.length > 0 && !hits.some(([lo, hi]) => lo <= s && t <= hi);
  };

  // Block [lo, hi) after now. Facts (no `on`) may contradict each other, so they're merged below, never checked pairwise.
  const occupy = (lo, hi, on) => {
    lo = Math.max(lo, now);
    if (hi <= lo) return;
    if (on) footprints.push(optional(lo, hi - lo, on));
    else blocked.push([lo, hi]);
  };

  for (let o of occs) {
    const e = prev.get(o.id), missed = e !== undefined && !happened(e);

    if (e && kept(e, underWay)) {                                               // 1. a fact or a pin: keep it
      occupy(...travel(e, events));
      also(keptStarts, o.name, clock(e.start));
      out.push(e);
      continue;
    }
    if (missed && e.cancelled) {  // not wanted this once: it takes no time and isn't made up
      out.push(e);
      continue;
    }

    if (o.fixed) {                                                              // 2. fixed: there or nowhere
      const s = o.ideal, t = o.ideal + o.dur;
      if (!e && s <= now) {  // from before you started: assume it's happening as desired
        occupy(s - o.before, t + o.after);
        isOver(o.id, t + o.after);
        if (t > now) out.push({ id: o.id, start: fmt(s), end: fmt(t) });
        continue;
      }
      if (missed || s <= now) {  // missed, or dropped earlier: it can't be made up
        if (missed || !("start" in e)) out.push(e);  // else it was planned for later today, and is now wanted at a time that's gone
        continue;
      }
      if (o.once || cutShort(o, s, t)) {
        occupy(s - o.before, t + o.after);
        isOver(o.id, t + o.after);
        if (s <= horizonEnd) out.push({ id: o.id, start: fmt(s), end: fmt(t) });
        continue;
      }
      const on = m.newBoolVar("");
      occupy(s - o.before, t + o.after, on);
      isOver(o.id, t + o.after, on);
      if (o.gap) also(gaps, o.name, optional(s, o.gap, on));
      cost.push(times(on, -DROP * o.prio).plus(DROP * o.prio));  // dropped only if a fact (say, late work) runs into it
      if (s <= horizonEnd) placed.push({ o, start: s, dur: o.dur, on });  // past the horizon it only blocks time
      continue;
    }

    const yours = ["wanted_start", "pinned", "happened", "not_before"].some(k => k in (e ?? {}));  // 3. flexible. What you decided about it
    const first = ends.get(o.follows);  // what it comes after, unless that's off
    if ((o.ideal > horizonEnd && !yours && !first && !followed.has(o.id)) || (!e && o.ideal < now)) continue;  // not planned yet, or from before you started
    if (first) o = { ...o, ideal: first.wanted + o.before };
    let lo = first ? now + o.before : Math.max(o.ideal - o.slide, now + o.before);
    const known = [missed ? e.end : "", e?.not_before ?? ""], notBefore = known[0] > known[1] ? known[0] : known[1];
    if (notBefore) lo = Math.max(lo, clock(notBefore) + o.before);  // never back into a slot it missed
    const hi = (first ? first.latest + o.before : o.ideal) + o.slide;
    if (lo > hi) {  // no time left where it may go
      out.push(missed ? e : entry(o, e, notBefore, { unplaced: true }));
      continue;
    }
    const start = m.newIntVar(lo, hi, ""), dur = m.newIntVar(o.min, o.dur, ""), on = m.newBoolVar("");
    const end = m.newIntVar(lo - o.before, hi + o.dur + o.after, "");
    footprints.push(m.newOptionalIntervalVar(start.minus(o.before), dur.plus(o.before + o.after), end, on, ""));
    if (o.gap) also(gaps, o.name, optional(start, o.gap, on));
    ends.set(o.id, { wanted: o.ideal + o.dur + o.after, over: start.plus(dur).plus(o.after), latest: hi + o.dur + o.after, on });
    const late = m.newIntVar(0, Math.max(hi - lo + o.slide, hi - o.ideal), "");  // |start - ideal|, only if placed
    atLeast(late.minus(start), -o.ideal, on);
    if (!first) atLeast(late.plus(start), o.ideal, on);
    cost.push(sum([late, times(dur, -2), times(on, -DROP)]).plus(2 * o.dur + DROP).times(o.prio));
    if (first) {  // it stays right behind the other one. That's cheap, so the other one isn't moved for it
      const wait = m.newIntVar(0, o.slide, "");
      m.addLinearConstraint(sum([start.minus(first.over).minus(wait)]), o.before, o.before).onlyEnforceIf(on);
      if (first.on) m.addBoolAnd([first.on]).onlyEnforceIf(on);
      stay.push(wait);
    } else if (e && "start" in e && !missed) {                                  // stability: stay near last plan
      const was = clock(e.start), moved = m.newIntVar(0, Math.abs(was - lo) + Math.abs(was - hi), "");
      atLeast(moved.minus(start), -was, on);
      atLeast(moved.plus(start), was, on);
      stay.push(moved);
    }
    placed.push({ o, start, dur, on, e, notBefore });
  }

  const modeled = new Set(occs.map(o => o.id));                                 // 4. the rest of the log
  for (const e of live) {
    if (modeled.has(e.id)) continue;
    if (kept(e, underWay)) {
      occupy(...travel(e, events));
      also(keptStarts, nameOf(e.id), clock(e.start));
      out.push(e);
    } else if ("start" in e ? clock(e.start) <= now : dateOf(e.id) < dayText(today)) {  // an old miss, or an old "unplaced" record
      out.push(e);
    }
  }

  for (const [name, sessions] of gaps) {  // the gap to sessions done or pinned. Those may be closer to each other: that's up to you
    for (const s of keptStarts.get(name) ?? []) {
      const { gap } = events.get(name);
      if (s + gap > now) for (const session of sessions) m.addNoOverlap([interval(s, gap), session]);
    }
  }
  const merged = [];
  for (const [lo, hi] of blocked.sort((a, b) => a[0] - b[0] || a[1] - b[1])) {
    const last = merged.at(-1);
    if (last && lo <= last[1]) last[1] = Math.max(last[1], hi);
    else merged.push([lo, hi]);
  }
  footprints.push(...merged.map(([lo, hi]) => interval(lo, hi - lo)));
  m.addNoOverlap(footprints);
  for (const sessions of gaps.values()) m.addNoOverlap(sessions);
  m.minimize(sum(cost).times(2).plus(sum(stay)));  // twice, so that even at priority 1 being sooner is worth more than staying put

  const answer = solver(m);
  if (!["OPTIMAL", "FEASIBLE"].includes(answer.status)) throw new Mistake(`no schedule: ${answer.status}`);

  const value = x => typeof x === "number" ? x : answer.value(x), label = id => "  " + id + " ".repeat(Math.max(0, 22 - [...id].length)) + " ";
  for (const { o, start, dur, on, e, notBefore } of placed) {
    if (!value(on)) {
      out.push(e && !happened(e) ? e : entry(o, e, notBefore, { unplaced: true }));
      continue;
    }
    const s = value(start), d = value(dur), notes = [];
    out.push(entry(o, e, notBefore, { start: fmt(s), end: fmt(s + d) }));
    if (s !== o.ideal) notes.push(`moved ${fmt(o.ideal)} -> ${fmt(s)}`);
    if (d !== o.dur) notes.push(`shortened ${o.dur} -> ${d} min`);
    if (notes.length) log(label(o.id) + notes.join(", "));
  }
  for (const e of out) if (e.unplaced && dateOf(e.id) >= dayText(today)) log(label(e.id) + "DROPPED: nowhere left within its slide");
  log(`  ${answer.status}, cost ${answer.cost.toFixed(0)}, ${answer.seconds.toFixed(2)}s`);
  return out;
}

// ---- live.toml

const order = e => e.start || dateOf(e.id);  // entries by start; an unplaced one sorts at the start of its day

// JSON writes strings, numbers, lists and true/false the way TOML does, but for one character.
export const toml = v => Array.isArray(v) ? `[${v.map(toml).join(", ")}]` : JSON.stringify(v).replaceAll("\x7f", "\\u007f");

export function liveText(entries, now) {
  const lines = [`# live.toml, solved at ${fmt(now)}. Edit past entries only (end, happened = false),`,
    "# or pin a future one with pinned = true. Everything else after now gets re-solved.", ""];
  const sorted = [...entries].sort((a, b) => order(a) < order(b) ? -1 : order(a) > order(b) ? 1 : 0);
  for (const e of sorted) lines.push("[[entry]]", ...Object.entries(e).map(([k, v]) => `${k} = ${toml(v)}`), "");
  return lines.join("\n");
}
