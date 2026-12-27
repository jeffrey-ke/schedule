"""What every plan must satisfy, and what a plan costs, worked out from the README and not from solve.py.

    broken_rules(desiderata, live, now, plan) -> ["rule: what broke it", ...]
    cost(desiderata, live, now, plan) -> the number the planner minimizes

`now` is text ("2026-12-14 16:00"). Overlaps the app allows:
  - Anything the user fixed in place (started or on the way there, pinned, or a one-off at a set time) may overlap anything else that is.
  - An event that never moves may be overlapped by any of those that leaves some of it.
Nothing else may overlap, travel included. Only time after `now` counts.
"""
import re
from datetime import date, datetime

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SETS = {"daily": DAYS, "weekdays": DAYS[:5], "weekend": DAYS[5:]}


def at(text):
    d = datetime.strptime(text, "%Y-%m-%d %H:%M")
    return d.toordinal() * 1440 + d.hour * 60 + d.minute


def length(value):
    if isinstance(value, int):
        return value
    return sum(int(n) * {"d": 1440, "h": 60, "m": 1}[unit] for n, unit in re.findall(r"(\d+)([dhm])", value))


def wanted(desiderata, first, last):
    """{id: what is wanted} for the days first..last (ordinals)."""
    out = {}
    for ev in desiderata["event"]:
        get = lambda key, default=0: length(ev.get(key, default))
        want = {"name": ev["name"], "fixed": ev.get("fixed", False), "once": ev["when"][0][0].isdigit(),
                "full": get("minutes"), "least": get("min_minutes", ev["minutes"]), "slide": get("slide"),
                "before": get("before"), "after": get("after"), "gap": get("gap"),
                "priority": ev.get("priority", 1000 if ev.get("fixed") else 0)}
        want["follows"] = ev.get("follows") if want["once"] and not want["fixed"] else None
        for n in range(first, last + 1):
            day = date.fromordinal(n)
            for when in ev["when"]:
                spec, hm = when.split()
                if spec == str(day) or DAYS[day.weekday()] in SETS.get(spec, [spec]):
                    out[f"{ev['name']}@{day}"] = dict(want, ideal=at(f"{day} {hm}"))
    return out


def wants_around(desiderata, live, now, horizon_days):
    """With what was changed for one day only: unpinned, or dragged to where it's wanted instead."""
    today = now // 1440
    pairs = [(ev["when"][0][:10], ev["follows"].rsplit("@", 1)[1]) for ev in desiderata["event"] if ev.get("follows")]
    days = [date.fromisoformat(d).toordinal() for d in [e["id"].rsplit("@", 1)[1] for e in live] + [d for pair in pairs for d in pair]]
    wants = wanted(desiderata, min(days + [today - 1]), max(days + [today + horizon_days + 30]))
    for e in live:
        w = wants.get(e["id"])
        if w and w["fixed"] and e.get("pinned") is False:
            w.update(fixed=False, slide=180)
        if w and not w["fixed"] and "wanted_start" in e:
            full = at(e["wanted_end"]) - at(e["wanted_start"])
            w.update(ideal=at(e["wanted_start"]), full=full, least=min(w["least"], full) if w["least"] < w["full"] else full, follows=None)
    return wants


def followed(id, wants, old, new, now, leaving):
    """For an event that comes after another one that's planned: (when that one should be over, when it is), travel included."""
    x = wants[id]["follows"]
    if not x or not happened(new.get(x, {})):
        return None
    w = wants.get(x, {"after": 0})
    over = at(new[x]["end"]) + w["after"]
    if x not in wants or w["fixed"] or is_kept(old.get(x), now, leaving):
        return over, over
    first = followed(x, wants, old, new, now, leaving)
    return (first[0] + w["before"] if first else w["ideal"]) + w["full"] + w["after"], over


def happened(e):
    return "start" in e and e.get("happened", True)


def is_kept(e, now, leaving):
    """Started, on the way there, or pinned: the planner has no say."""
    return e is not None and happened(e) and (at(e["start"]) <= now or e["id"] in leaving or e.get("pinned", False))


def on_the_way(desiderata, live, now):
    """The ids of what you've left for but hasn't started. You can't have left while something that started before still goes on, its way back included."""
    travel = {ev["name"]: (length(ev.get("before", 0)), length(ev.get("after", 0))) for ev in desiderata["event"]}
    around = lambda e: travel.get(e["id"].rsplit("@", 1)[0], (0, 0))
    coming = [(e["id"], at(e["start"]) - around(e)[0]) for e in live if happened(e) and at(e["start"]) > now]
    return {id for id, leave in coming if leave <= now
            and not any(at(e["end"]) + around(e)[1] > leave for e in live if happened(e) and at(e["start"]) <= now)}


def hit(a, b):
    return a[0] < b[1] and b[0] < a[1]


def covered(span, others):
    reached = span[0]
    for lo, hi in sorted(others):
        if lo <= reached:
            reached = max(reached, hi)
    return reached >= span[1]


def broken_rules(desiderata, live, now, plan, horizon_days=14, missed_slots=()):
    """missed_slots: (id, start, end) of misses from earlier solves, which must never be used again either."""
    now = at(now)
    wants, leaving = wants_around(desiderata, live, now, horizon_days), on_the_way(desiderata, live, now)
    old, new = {e["id"]: e for e in live}, {e["id"]: e for e in plan}
    slots = list(missed_slots) + [(e["id"], e["start"], e["end"]) for e in live if "start" in e and not happened(e)]
    broken = []

    def object_to(rule, detail):
        broken.append(f"{rule}: {detail}")

    if len(new) != len(plan):
        object_to("twice", sorted(e["id"] for e in plan if plan.count(e) > 1 or new[e["id"]] is not e))
    for e in plan:
        try:
            ok = at(e["start"]) < at(e["end"]) if "start" in e else e.get("unplaced") is True
        except (KeyError, ValueError):
            ok = False
        if not ok:
            object_to("malformed", e)
    if broken:
        return broken

    # The record
    for id, e in old.items():
        w = wants.get(id)
        if is_kept(e, now, leaving) and new.get(id) != e:
            object_to("kept", f"{e} became {new.get(id)}")
        elif "start" in e and not happened(e) and (w["fixed"] or e.get("cancelled") if w else at(e["start"]) <= now) and new.get(id) != e:
            object_to("miss forgotten", f"{e} became {new.get(id)}")
        elif w and not w["fixed"] and any(new.get(id, {}).get(k) != e[k] for k in ("wanted_start", "wanted_end") if k in e):
            object_to("wish forgotten", f"{e} became {new.get(id)}")
        elif w and e.get("pinned") is False and new.get(id, {}).get("pinned") is not False:
            object_to("unpinning forgotten", f"{e} became {new.get(id)}")
        elif e.get("unplaced") and id.rsplit("@", 1)[1] < str(date.fromordinal(now // 1440)) and id not in new:
            object_to("missing", f"{id}, an old record")

    # Nothing goes missing
    for id, w in wants.items():
        due = now <= w["ideal"] <= now + horizon_days * 1440
        under_way = w["fixed"] and w["ideal"] < now < w["ideal"] + w["full"] and id not in old
        # an event that never moves, now wanted at a time already gone, has nowhere to go
        pending = id in old and w["ideal"] < now and not (w["fixed"] and happened(old[id]) and not is_kept(old[id], now, leaving))
        if (due or under_way or pending) and id not in new:
            object_to("missing", id)

    def may_still_come(id):
        w, e = wants.get(id), old.get(id, {})
        return bool(w) and not w["fixed"] and not w["follows"] and not e.get("cancelled") and happened(e) and w["ideal"] + w["slide"] >= now + w["before"]

    # Each entry on its own
    spans = []  # (id, kind, time after now with travel)
    travel = {ev["name"]: (length(ev.get("before", 0)), length(ev.get("after", 0))) for ev in desiderata["event"]}
    for id, e in new.items():
        w, was = wants.get(id), old.get(id)
        kept = is_kept(was, now, leaving)
        if w is None and e != was:
            object_to("not wanted", e)
        if not kept and "start" in e and not happened(e) and e != was:
            object_to("invented miss", e)
        if not happened(e):
            continue
        s, t = at(e["start"]), at(e["end"])
        assumed = bool(w) and w["fixed"] and was is None and s <= now
        if w and not kept:
            if w["fixed"]:
                if (s, t) != (w["ideal"], w["ideal"] + w["full"]):
                    object_to("never moves", e)
                if s < now and not assumed:
                    object_to("in the past", e)
            else:
                other = followed(id, wants, old, new, now, leaving)
                if other and s - w["before"] < other[1]:
                    object_to("too early", f"{e} comes after {new[w['follows']]}")
                if (s - w["before"] - other[1] if other else abs(s - w["ideal"])) > w["slide"]:
                    object_to("slide", e)
                if may_still_come(w["follows"]) and new.get(w["follows"], {}).get("unplaced"):
                    object_to("too early", f"{e} comes after one that has no place yet")
                if not w["least"] <= t - s <= w["full"]:
                    object_to("length", e)
                if s - w["before"] < now:
                    object_to("in the past", f"{e}, with {w['before']} min of travel before it")
            if any(id == i and hit((s, t), (at(a), at(b))) for i, a, b in slots):
                object_to("missed slot", e)
        kind = ("exact" if w and w["fixed"] and w["once"] else "pin" if kept and e.get("pinned") else
                "fact" if kept or assumed or w is None else "fixed" if w["fixed"] else "movable")
        before, after = travel.get(id.rsplit("@", 1)[0], (0, 0))
        lo, hi = max(now, s - before), t + after
        if hi > lo:
            spans.append((id, kind, (lo, hi)))

    # Overlaps
    claims = {id: span for id, kind, span in spans if kind in ("exact", "pin", "fact")}

    def core(id):
        return wants[id]["ideal"], wants[id]["ideal"] + wants[id]["full"]

    def may_overlap(id, kind):
        if kind == "fixed":
            hits = [c for c in claims.values() if hit(c, footprint(id))]
            return bool(hits) and not any(covered(core(id), [c]) for c in hits)
        return kind != "movable"

    def footprint(id):
        s, t = core(id)
        return max(now, s - wants[id]["before"]), t + wants[id]["after"]

    for i, (a, kind_a, span_a) in enumerate(spans):
        for b, kind_b, span_b in spans[i + 1:]:
            if hit(span_a, span_b) and not (may_overlap(a, kind_a) and may_overlap(b, kind_b)):
                object_to("overlap", f"{new[a]} and {new[b]}")

    # An event that never moves is dropped only for a reason: all of it is claimed, or something else is in the way
    for id, w in wants.items():
        if w["fixed"] and w["ideal"] > now and new.get(id, {}).get("unplaced"):
            in_the_way = [span for i, kind, span in spans if kind in ("fact", "fixed") or kind == "pin" and i in wants and wants[i]["fixed"]]
            in_the_way += [footprint(i) for i, x in wants.items() if x["fixed"] and x["ideal"] > now + horizon_days * 1440]
            if w["once"] or not (covered(core(id), claims.values()) or any(hit(footprint(id), span) for span in in_the_way)):
                object_to("dropped for nothing", id)

    # Time apart
    for id, kind, _ in spans:
        if kind == "movable" and wants[id]["gap"]:
            for other, e in new.items():
                if other != id and other.rsplit("@", 1)[0] == wants[id]["name"] and happened(e):
                    if abs(at(e["start"]) - at(new[id]["start"])) < wants[id]["gap"]:
                        object_to("gap", f"{new[id]} and {e}")
    return broken


def cost(desiderata, live, now, plan, horizon_days=14):
    """2 x priority x (minutes moved + 2 x minutes shortened + 20000 if dropped) + minutes moved from the last plan.
    One that comes after another has moved if it starts later than right after that one's usual time; and instead of the last
    plan, what counts is how long it waits once that one is over."""
    now, old, total = at(now), {e["id"]: e for e in live}, 0
    wants, leaving = wants_around(desiderata, live, now, horizon_days), on_the_way(desiderata, live, now)
    new = {e["id"]: e for e in plan}
    for e in plan:
        w, was = wants.get(e["id"]), old.get(e["id"], {})
        if w is None or is_kept(was, now, leaving) or was.get("cancelled") or w["fixed"] and (w["ideal"] <= now or was.get("happened") is False):
            continue  # nothing was decided
        if not happened(e):
            total += 2 * w["priority"] * 20000
            continue
        s, t = at(e["start"]), at(e["end"])
        if other := followed(e["id"], wants, old, new, now, leaving):
            should, over = other
            total += 2 * w["priority"] * (max(0, s - w["before"] - should) + 2 * (w["full"] - (t - s))) + s - w["before"] - over
            continue
        total += 2 * w["priority"] * (abs(s - w["ideal"]) + 2 * (w["full"] - (t - s)))
        if happened(was) and not w["fixed"]:
            total += abs(s - at(was["start"]))
    return total


def dropped(plan):
    return sorted(e["id"] for e in plan if not happened(e))
