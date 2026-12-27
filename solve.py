"""live' = solve(desiderata, live, now): re-plan everything after now.

    uv run python solve.py desiderata.toml live.toml --now "2026-12-14 16:00"

Time is a line, not a repeating week. Entries are named and timed by date (judo@2026-12-14,
"2026-12-14 16:45"), so a miss or a pin belongs to one day only. Each solve plans the next
`--horizon` days; weeks exist only in how you display the result.

Rules for the live file:
  - An entry that has begun is a fact: the solver copies it unchanged. It begins when you leave for it (`before`), unless
    something that started earlier ran into that. Edit its `end` if it ran long; set `happened = false` if it didn't happen.
  - A missed flexible entry goes back into the pool and is re-placed after `now` if its slide
    allows, even past a weekend, but never back into the slot it missed. Setting `happened = false`
    on a future entry skips it the same way. A missed fixed entry stays recorded as missed.
    Add `cancelled = true` beside it and a flexible one isn't made up either.
  - Everything in the future is the solver's, except entries you mark `pinned = true`. `pinned = false` lets a fixed one move that day.
  - wanted_start and wanted_end are where you dragged an entry: that day the solver aims for there instead.
  - An added event can come after another one: `follows = "judo@2026-12-14"` in the desiderata. It's then wanted as soon as that
    one is over, and never sooner. When that one is off, it goes by its own time.
  - not_before is written by the solver: the event was missed or skipped until then, and never goes back there.
  - Past occurrences with no entry at all are from before you started: fixed ones are assumed
    to happen as desired, flexible ones are ignored.
"""
import argparse, json, math, pathlib, tomllib
from datetime import date, datetime, timedelta
from ortools.sat.python import cp_model

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SETS = {"daily": DAYS, "weekdays": DAYS[:5], "weekend": DAYS[5:]}
EPOCH = datetime(2000, 1, 3)  # a Monday. Times are local wall-clock minutes since then.
LOOSE = 3 * 60  # how far an event that never moves can, on a day it's unpinned
DROP = 20000  # dropping costs priority x DROP, more than any move of up to two weeks


def minutes(s):  # "1h30m", "6d", 45
    if isinstance(s, int):
        return s
    total, num = 0, ""
    for ch in s:
        if ch.isdigit():
            num += ch
        else:
            total, num = total + int(num) * {"m": 1, "h": 60, "d": 1440}[ch], ""
    return total + int(num or 0)  # "1h30", "45"


def clock(s):  # "2026-12-14 16:45" -> minutes since EPOCH
    return int((datetime.fromisoformat(s) - EPOCH).total_seconds()) // 60


def fmt(t):
    return (EPOCH + timedelta(minutes=t)).strftime("%Y-%m-%d %H:%M")


def normalize(ev):
    dur = minutes(ev["minutes"])
    return {
        "name": ev["name"], "when": ev["when"], "dur": dur,
        "min": minutes(ev.get("min_minutes", dur)), "slide": minutes(ev.get("slide", 0)),
        "prio": ev.get("priority", 1000 if ev.get("fixed") else 0), "fixed": ev.get("fixed", False),
        "before": minutes(ev.get("before", 0)), "after": minutes(ev.get("after", 0)),
        "gap": minutes(ev.get("gap", 0)),
        "once": ev["when"][0][0].isdigit(),  # a one-off: `when` is a date, ["2026-12-15 14:00"], not a day of the week
        "follows": ev.get("follows") if ev["when"][0][0].isdigit() and not ev.get("fixed") else None,  # the entry it comes after
    }


def turns(desiderata):
    """{the id of each event that comes after another: how many it comes after, one after the other}"""
    after = {f"{e['name']}@{e['when'][0][:10]}": e["follows"] for e in map(normalize, desiderata["event"]) if e["follows"]}

    def count(id, seen=()):
        if id in seen:
            raise ValueError(f"“{id.rsplit('@', 1)[0]}” comes after itself")
        return 1 + count(after[id], (*seen, id)) if id in after else 0
    return {id: count(id) for id in after}


def expand(desiderata, first, last):
    """One occurrence per (event, date) for the dates first..last."""
    occs = {}
    for i in range((last - first).days + 1):
        day = first + timedelta(days=i)
        for ev in map(normalize, desiderata["event"]):
            for w in ev["when"]:
                spec, hm = w.split()
                if DAYS[day.weekday()] in SETS.get(spec, [spec]) or spec == str(day):
                    o = dict(ev, id=f"{ev['name']}@{day}", ideal=clock(f"{day} {hm}"))
                    if o["id"] in occs:
                        raise ValueError(f"two '{ev['name']}' on {day}: give the second one another name")
                    occs[o["id"]] = o
    return list(occs.values())


def travel(e, events):
    """From leaving for an entry to being back. events: the desiderata's, normalized, by name."""
    o = events.get(e["id"].rsplit("@", 1)[0], {"before": 0, "after": 0})
    return clock(e["start"]) - o["before"], clock(e["end"]) + o["after"]


def begun(desiderata, live, now):
    """The ids of the entries that have begun. You're on your way to one from when you leave for it, unless something that
    started earlier ran into that: then you haven't left."""
    events = {e["name"]: e for e in map(normalize, desiderata["event"])}
    planned = [e for e in live if "start" in e]
    started = [e for e in planned if clock(e["start"]) <= now]
    back = max((travel(e, events)[1] for e in started if e.get("happened", True)), default=0)
    return {e["id"] for e in started} | {e["id"] for e in planned if e.get("happened", True) and back <= travel(e, events)[0] <= now}


def kept(e, under_way):
    """Whether the solver has no say in this entry: it has begun (see above), or you pinned it."""
    return "start" in e and e.get("happened", True) and (e["id"] in under_way or e.get("pinned", False))


def that_day(o, e):
    """What's wanted of an occurrence, given its entry: that day it may be unpinned, or wanted where you dragged it."""
    e = e or {}
    if o["fixed"] and e.get("pinned") is False:
        o = dict(o, fixed=False, slide=LOOSE, min=o["dur"])
    if not o["fixed"] and "wanted_start" in e:
        ideal, dur = clock(e["wanted_start"]), clock(e["wanted_end"]) - clock(e["wanted_start"])
        o = dict(o, ideal=ideal, dur=dur, min=min(o["min"], dur) if o["min"] < o["dur"] else dur, follows=None)
    return o


def entry(o, e, not_before, **where):
    """A line of the plan. It keeps what you decided for that day (that_day), and one that was missed or skipped remembers
    it, so that no later solve puts it back there."""
    keep = {k: v for k, v in (e or {}).items() if k in ("wanted_start", "wanted_end") or (k, v) == ("pinned", False)}
    return {"id": o["id"], **where, **keep, **({"not_before": not_before} if not_before else {})}


def solve(desiderata, live, now, horizon_days=14, log=print):
    m = cp_model.CpModel()
    prev, under_way = {e["id"]: e for e in live}, begun(desiderata, live, now)
    footprints, blocked, gaps, kept_starts, cost, stay, placed, out = [], [], {}, {}, [], [], [], []
    horizon_end = now + horizon_days * 1440

    # Look back far enough to see anything that still matters now (a missed event that can
    # still slide, a gap still running), and past the horizon far enough to see what's there.
    reach = max(max(e["slide"], e["gap"], e["before"] + e["dur"] + e["after"])
                for e in map(normalize, desiderata["event"]))
    today = (EPOCH + timedelta(minutes=now)).date()
    pad = timedelta(days=math.ceil(reach / 1440))
    still_to_come = lambda t: t is not None and clock(t) > now
    postponed = [date.fromisoformat(e["id"].rsplit("@", 1)[1]) for e in live
                 if not kept(e, under_way) and (still_to_come(e.get("start")) or still_to_come(e.get("wanted_start")))]
    ahead = [d for e in live if not kept(e, under_way) for d in (e["id"].rsplit("@", 1)[1], e.get("wanted_start", "")[:10]) if d]
    order, followed = turns(desiderata), {e["follows"] for e in map(normalize, desiderata["event"]) if e["follows"]}
    ahead += [id.rsplit("@", 1)[1] for id in (*order, *followed)]
    last = max([today + timedelta(days=horizon_days)] + [date.fromisoformat(d) for d in ahead]) + pad
    occs = [that_day(o, prev.get(o["id"])) for o in expand(desiderata, min(postponed + [today - pad]), last)]
    occs.sort(key=lambda o: order.get(o["id"], 0))  # what comes after another one, after it

    # What has begun, what's pinned, and one-offs at a set time stay where they are, whatever they run into. An event that
    # never moves gives up only the time they take (a dentist during work doesn't cancel work); it's dropped if one covers it all.
    events = {o["name"]: o for o in map(normalize, desiderata["event"])}
    cuts = [travel(e, events) for e in live if kept(e, under_way)]
    # What others can come after: when it's over, travel included (as wanted, as planned, the latest), and whether it's on.
    ends = {e["id"]: (t, t, t, None) for e in live if kept(e, under_way) for t in travel(e, events)[1:]}
    cuts += [(o["ideal"] - o["before"], o["ideal"] + o["dur"] + o["after"]) for o in occs
             if o["once"] and o["fixed"] and prev.get(o["id"], {}).get("happened", True) and not kept(prev.get(o["id"], {}), under_way)]

    def cut_short(o, s, t):
        hits = [(lo, hi) for lo, hi in cuts if lo < t + o["after"] and s - o["before"] < hi]
        return bool(hits) and not any(lo <= s and t <= hi for lo, hi in hits)

    def occupy(lo, hi, on=None):
        """Block [lo, hi) after now. Facts (on=None) may contradict each other, say work and judo
        both "until 18:00", so they're merged into one blocked span below, never checked pairwise."""
        lo = max(lo, now)
        if hi > lo and on is None:
            blocked.append((lo, hi))
        elif hi > lo:
            footprints.append(m.new_optional_fixed_size_interval_var(lo, hi - lo, on, ""))

    for o in occs:
        e = prev.get(o["id"])
        missed = e is not None and not e.get("happened", True)

        if e and kept(e, under_way):                                            # 1. a fact or a pin: keep it
            occupy(*travel(e, events))
            kept_starts.setdefault(o["name"], []).append(clock(e["start"]))
            out.append(e)
            continue

        if missed and e.get("cancelled"):  # not wanted this once: it takes no time and isn't made up
            out.append(e)
            continue

        if o["fixed"]:                                                          # 2. fixed: there or nowhere
            s, t = o["ideal"], o["ideal"] + o["dur"]
            if e is None and s <= now:  # from before you started: assume it's happening as desired
                occupy(s - o["before"], t + o["after"])
                ends[o["id"]] = (t + o["after"],) * 3 + (None,)
                if t > now:
                    out.append({"id": o["id"], "start": fmt(s), "end": fmt(t)})
                continue
            if missed or s <= now:  # missed, or dropped earlier: it can't be made up
                if missed or "start" not in e:  # else it was planned for later today, and is now wanted at a time that's gone
                    out.append(e)
                continue
            if o["once"] or cut_short(o, s, t):
                occupy(s - o["before"], t + o["after"])
                ends[o["id"]] = (t + o["after"],) * 3 + (None,)
                if s <= horizon_end:
                    out.append({"id": o["id"], "start": fmt(s), "end": fmt(t)})
                continue
            on = m.new_bool_var("")
            occupy(s - o["before"], t + o["after"], on)
            ends[o["id"]] = (t + o["after"],) * 3 + (on,)
            if o["gap"]:
                gaps.setdefault(o["name"], []).append(m.new_optional_fixed_size_interval_var(s, o["gap"], on, ""))
            cost.append(o["prio"] * DROP * (1 - on))  # dropped only if a fact (say, late work) runs into it
            if s <= horizon_end:  # past the horizon it only blocks time, and isn't written out yet
                placed.append((o, s, o["dur"], on, None, None))
            continue

        yours = e and e.keys() & {"wanted_start", "pinned", "happened", "not_before"}  # what you decided about it    # 3. flexible
        first = ends.get(o["follows"])  # what it comes after, unless that's off
        if o["ideal"] > horizon_end and not (yours or first or o["id"] in followed) or (e is None and o["ideal"] < now):
            continue  # not planned yet, or from before you started
        if first:
            wanted, over, latest, first_on = first
            o = dict(o, ideal=wanted + o["before"])
        lo = now + o["before"] if first else max(o["ideal"] - o["slide"], now + o["before"])
        not_before = max(e["end"] if missed else "", (e or {}).get("not_before", ""))  # "2026-12-14 18:15", or ""
        if not_before:  # never back into a slot it missed
            lo = max(lo, clock(not_before) + o["before"])
        hi = (latest + o["before"] if first else o["ideal"]) + o["slide"]
        if lo > hi:  # no time left where it may go
            out.append(e if missed else entry(o, e, not_before, unplaced=True))
            continue
        start = m.new_int_var(lo, hi, "")
        dur = m.new_int_var(o["min"], o["dur"], "")
        on = m.new_bool_var("")
        end = m.new_int_var(lo - o["before"], hi + o["dur"] + o["after"], "")
        footprints.append(m.new_optional_interval_var(start - o["before"], dur + o["before"] + o["after"], end, on, ""))
        if o["gap"]:
            gaps.setdefault(o["name"], []).append(m.new_optional_fixed_size_interval_var(start, o["gap"], on, ""))
        ends[o["id"]] = (o["ideal"] + o["dur"] + o["after"], start + dur + o["after"], hi + o["dur"] + o["after"], on)
        late = m.new_int_var(0, max(hi - lo + o["slide"], hi - o["ideal"]), "")  # |start - ideal|, only if placed
        m.add(late >= start - o["ideal"]).only_enforce_if(on)
        if not first:
            m.add(late >= o["ideal"] - start).only_enforce_if(on)
        cost.append(o["prio"] * (late + 2 * (o["dur"] - dur) + DROP * (1 - on)))
        if first:  # it stays right behind the other one. That's cheap, so the other one isn't moved for it
            wait = m.new_int_var(0, o["slide"], "")
            m.add(start - over - wait == o["before"]).only_enforce_if(on)
            if first_on is not None:
                m.add_bool_and(first_on).only_enforce_if(on)
            stay.append(wait)
        elif e and "start" in e and not missed:                                 # stability: stay near last plan
            moved = m.new_int_var(0, abs(clock(e["start"]) - lo) + abs(clock(e["start"]) - hi), "")
            m.add(moved >= start - clock(e["start"])).only_enforce_if(on)
            m.add(moved >= clock(e["start"]) - start).only_enforce_if(on)
            stay.append(moved)
        placed.append((o, start, dur, on, e, not_before))

    modeled = {o["id"] for o in occs}                                           # 4. the rest of the log
    for e in live:
        if e["id"] in modeled:
            continue
        if kept(e, under_way):
            occupy(*travel(e, events))
            kept_starts.setdefault(e["id"].rsplit("@", 1)[0], []).append(clock(e["start"]))
            out.append(e)
        elif "start" in e and clock(e["start"]) <= now:  # an old miss
            out.append(e)
        elif "start" not in e and e["id"].rsplit("@", 1)[1] < fmt(now)[:10]:
            out.append(e)  # an old "unplaced" record

    for name, ivs in gaps.items():  # the gap to sessions done or pinned. Those may be closer to each other: that's up to you
        for s in kept_starts.get(name, []):
            for iv in ivs if s + events[name]["gap"] > now else []:
                m.add_no_overlap([m.new_fixed_size_interval_var(s, events[name]["gap"], ""), iv])
    merged = []
    for lo, hi in sorted(blocked):
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    footprints += [m.new_fixed_size_interval_var(lo, hi - lo, "") for lo, hi in merged]
    m.add_no_overlap(footprints)
    for ivs in gaps.values():
        m.add_no_overlap(ivs)
    m.minimize(2 * sum(cost) + sum(stay))  # twice, so that even at priority 1 being sooner is worth more than staying put

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1  # deterministic: same inputs, same plan
    solver.parameters.linearization_level = 2  # much faster here for one-day disruptions: 0.05 s instead of up to 2 s, same cost
    # A week full of conflicts can take long to prove optimal, though the best plan turns up early. This limit
    # counts work, not seconds (2 is up to about 9 s), so stopping early gives the same plan every time too.
    solver.parameters.max_deterministic_time = 2
    status = solver.solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise SystemExit(f"no schedule: {solver.status_name(status)}")

    for o, start, dur, on, e, not_before in placed:
        if not solver.value(on):
            out.append(e if e and not e.get("happened", True) else entry(o, e, not_before, unplaced=True))
            continue
        s, d = solver.value(start), solver.value(dur)  # constants pass through value() unchanged
        out.append(entry(o, e, not_before, start=fmt(s), end=fmt(s + d)))
        notes = []
        if s != o["ideal"]:
            notes.append(f"moved {fmt(o['ideal'])} -> {fmt(s)}")
        if d != o["dur"]:
            notes.append(f"shortened {o['dur']} -> {d} min")
        if notes:
            log(f"  {o['id']:<22} " + ", ".join(notes))
    for e in out:
        if e.get("unplaced") and e["id"].rsplit("@", 1)[1] >= fmt(now)[:10]:
            log(f"  {e['id']:<22} DROPPED: nowhere left within its slide")
    log(f"  {solver.status_name(status)}, cost {solver.objective_value:.0f}, {solver.wall_time:.2f}s")
    return out


def order(e):  # entries by start; an unplaced one sorts at the start of its day
    return e.get("start") or e["id"].rsplit("@", 1)[1]


def toml(v):  # JSON writes strings, numbers and true/false the way TOML does, but for one character
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def write(entries, path, now):
    lines = [f"# live.toml, solved at {fmt(now)}. Edit past entries only (end, happened = false),",
             "# or pin a future one with pinned = true. Everything else after now gets re-solved.", ""]
    for e in sorted(entries, key=order):
        lines.append("[[entry]]")
        for k, v in e.items():
            lines.append(f"{k} = {toml(v)}")
        lines.append("")
    pathlib.Path(path).write_text("\n".join(lines))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("desiderata")
    p.add_argument("live", help="the live file; a missing file means starting fresh")
    p.add_argument("--now", help='e.g. "2026-12-14 16:00"; default: the current time')
    p.add_argument("--horizon", type=int, default=14, help="days ahead to plan (default 14)")
    p.add_argument("-o", "--out", help="where to write; default overwrites the live file")
    a = p.parse_args()
    des = tomllib.loads(pathlib.Path(a.desiderata).read_text())
    lp = pathlib.Path(a.live)
    live = tomllib.loads(lp.read_text()).get("entry", []) if lp.exists() else []
    now = clock(a.now) if a.now else clock(datetime.now().strftime("%Y-%m-%d %H:%M"))
    write(solve(des, live, now, a.horizon), a.out or a.live, now)
