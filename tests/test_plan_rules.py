"""The planner's promises, checked at `solve(desiderata, live, now)` and at the live.toml that `write` leaves.

The rules and the cost are in plan_rules.py. After choosing different weights or rules on purpose:
    UPDATE_GOLDEN=1 uv run pytest tests/test_plan_rules.py
"""
import copy, json, os, pathlib, random, tomllib
import pytest
from plan_rules import at, broken_rules, cost, dropped, happened, wanted
from solve import clock, fmt, solve, write

HERE = pathlib.Path(__file__).parent
GOLDEN = HERE / "golden" / "plan_cost.json"
MON, TUE, WED, THU, FRI, SAT, SUN = (f"2026-12-{d}" for d in range(14, 21))
START = f"{MON} 00:00"

OPTION_A = tomllib.loads((HERE / "fixtures" / "option-a.toml").read_text())
TIGHT = tomllib.loads("""
event = [
  {name = "sleep", when = ["daily 22:00"], minutes = "9h", fixed = true},
  {name = "work", when = ["weekdays 09:00"], minutes = "8h", before = "30m", after = "30m", fixed = true},
  {name = "judo", when = ["Mon 18:00", "Wed 18:00", "Fri 18:00"], minutes = "1h30m", min_minutes = "45m", slide = "2d", before = "15m", after = "30m", gap = "20h", priority = 60},
  {name = "swim", when = ["Tue 18:00", "Thu 18:00"], minutes = "1h30m", min_minutes = "1h", slide = "1d", before = "20m", after = "20m", priority = 40},
  {name = "call", when = ["Mon 20:00", "Thu 20:00"], minutes = "45m", slide = "3h", priority = 80},
  {name = "read", when = ["daily 21:00"], minutes = "1h", min_minutes = "20m", slide = "1h30m", priority = 20},
]""")
OWLS = tomllib.loads("""
event = [
  {name = "sleep", when = ["daily 01:00"], minutes = "8h", fixed = true},
  {name = "film", when = ["Mon 22:00", "Fri 22:00"], minutes = "2h", min_minutes = "1h15m", slide = "1d", after = "15m", priority = 50},
  {name = "walk", when = ["daily 00:15"], minutes = "30m", slide = "2h", priority = 30},
]""")


def event(name, when, minutes=60, **fields):
    return {"name": name, "when": [when], "minutes": minutes, **fields}


def plus(desiderata, *events):
    return {"event": desiderata["event"] + list(events)}


def by_id(entries):
    return {e["id"]: e for e in entries}


def edit(live, changes):
    """One that isn't planned yet, because it's too far ahead, gets an entry, as in the app."""
    new = set(changes) - {e["id"] for e in live}
    assert all("start" in changes[id] for id in new), "the test edits something that isn't planned"
    return [{**e, **changes.get(e["id"], {})} for e in live] + [{"id": id, **changes[id]} for id in new]


def plan(desiderata, live, now):
    return solve(desiderata, live, clock(now), log=lambda line: None)


def play(desiderata, *steps):
    """Plan from Monday, then for each step (now, {id: changes}, *new events) edit and re-plan, as the app does.
    Every plan has to keep every rule. Returns (desiderata, live before the last solve, now, the last plan)."""
    live, now = [], START
    out = plan(desiderata, live, now)
    assert broken_rules(desiderata, live, now, out) == []
    for now, changes, *events in steps:
        live, desiderata = edit(out, changes), plus(desiderata, *events)
        given = copy.deepcopy((desiderata, live))
        out = plan(desiderata, live, now)
        assert (desiderata, live) == given, "solve changed its input"
        assert broken_rules(desiderata, live, now, out) == []
    return desiderata, live, now, out


MISSED = {"happened": False}
CANCELLED = {"happened": False, "cancelled": True}
LATE = {  # {scenario: (desiderata, *steps)}
    "nothing happens": (OPTION_A,),
    "work an hour late": (OPTION_A, (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 17:30"}})),
    "work into the evening": (OPTION_A, (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 21:00"}})),
    "work past bedtime": (OPTION_A, (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 22:45"}})),
    "work ends early": (OPTION_A, (f"{MON} 15:00", {f"work@{MON}": {"end": f"{MON} 15:00"}})),
    "tight: work an hour late": (TIGHT, (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 18:00"}})),
    "tight: late three days running": (TIGHT, *((f"{d} 16:30", {f"work@{d}": {"end": f"{d} 19:00"}}) for d in (MON, TUE, WED))),
    "dropped, and long ago": (OPTION_A, (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 21:00"}}), ("2027-01-02 09:00", {})),
    "overslept": (TIGHT, (f"{TUE} 06:30", {f"sleep@{MON}": {"end": f"{TUE} 09:30"}})),
}
MISSES = {
    "judo missed": (OPTION_A, (f"{MON} 22:00", {f"judo@{MON}": MISSED})),
    "judo skipped ahead": (OPTION_A, (f"{MON} 12:00", {f"judo@{MON}": MISSED})),
    "judo cancelled ahead": (OPTION_A, (f"{MON} 12:00", {f"judo@{MON}": CANCELLED}), (f"{TUE} 09:00", {})),
    "judo cancelled once it began": (OPTION_A, (f"{MON} 17:00", {f"judo@{MON}": CANCELLED}), (f"{TUE} 09:00", {})),
    "tight: cancelled, so the next needn't wait": (TIGHT, (f"{MON} 12:00", {f"judo@{MON}": CANCELLED}), (f"{TUE} 16:00", {})),
    "tidying missed on the weekend": (OPTION_A, (f"{SAT} 12:30", {f"tidying@{SAT}": MISSED})),
    "fixed ones missed and skipped": (OPTION_A, (f"{TUE} 22:00", {f"chess@{TUE}": MISSED, f"group@{THU}": MISSED}), (f"{WED} 09:00", {})),
    "missed with no room left": (OPTION_A, (f"{MON} 21:00", {f"call@{MON}": MISSED}), (f"{TUE} 09:00", {})),
    "tight: judo missed, too soon after for the next": (TIGHT, (f"{MON} 18:30", {f"judo@{MON}": MISSED})),
    "tight: next judo waits for the last one": (TIGHT, (f"{MON} 12:00", {f"judo@{MON}": MISSED}), (f"{TUE} 21:00", {})),
}
PINS = {
    "pinned where it was": (OPTION_A, (START, {f"yoga@{SUN}": {"pinned": True}}), (f"{SUN} 09:00", {})),
    "pinned elsewhere": (OPTION_A, (START, {f"yoga@{SUN}": {"start": f"{SUN} 13:00", "end": f"{SUN} 14:00", "pinned": True}})),
    "a pin others make room for": (TIGHT, (START, {f"read@{WED}": {"start": f"{WED} 18:30", "end": f"{WED} 19:30", "pinned": True}}), (f"{WED} 19:00", {})),
    "a pinned session too near the next": (TIGHT, (START, {f"judo@{MON}": {"start": f"{TUE} 19:30", "end": f"{TUE} 21:00", "pinned": True},
                                                           f"swim@{TUE}": MISSED})),
    "a session done late, too near the next": (OPTION_A, (f"{MON} 22:00", {f"judo@{MON}": {"start": f"{MON} 21:10", "end": f"{MON} 22:00"}})),
    "a pin that covers a fixed one": (OPTION_A, (START, {f"tutor@{TUE}": {"start": f"{TUE} 19:30", "end": f"{TUE} 21:30", "pinned": True}})),
}


def to(day, start, end, **fields):
    """What dragging an event there writes: where it is, and that it's wanted there."""
    return {"start": f"{day} {start}", "end": f"{day} {end}", "wanted_start": f"{day} {start}", "wanted_end": f"{day} {end}", **fields}


LOOSE, LATER = {"pinned": False}, "2027-03-01"
MOVED = {
    "moved": (OPTION_A, (START, {f"judo@{MON}": to(MON, "19:00", "20:30")}), (f"{MON} 12:00", {})),
    "moved, then work runs late": (OPTION_A, (START, {f"judo@{MON}": to(MON, "19:00", "20:30")}), (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 20:00"}})),
    "moved onto something more important": (TIGHT, (START, {f"read@{WED}": to(WED, "18:30", "19:30")}), (f"{WED} 12:00", {})),
    "moved to another day": (OPTION_A, (START, {f"judo@{MON}": to(THU, "16:45", "18:15")}), (f"{WED} 12:00", {}), (f"{FRI} 12:00", {})),
    "moved and made shorter": (OPTION_A, (START, {f"judo@{MON}": to(MON, "17:00", "17:45")}), (f"{MON} 12:00", {})),
    "moved, missed, made up": (OPTION_A, (START, {f"judo@{MON}": to(MON, "19:00", "20:30")}), (f"{MON} 21:00", {f"judo@{MON}": MISSED}), (f"{TUE} 12:00", {})),
    "moved past the days that are planned": (OPTION_A, (START, {f"yoga@{SUN}": to("2027-01-06", "10:00", "11:00")}), (f"{WED} 12:00", {}),
                                             ("2026-12-30 12:00", {}), ("2027-01-06 09:00", {})),
    "added far ahead, then moved closer": (OPTION_A, (START, {f"errand@{LATER}": to("2027-01-20", "19:00", "20:00")}, event("errand", f"{LATER} 19:00", slide="2d", priority=50)),
                                           (f"{WED} 12:00", {})),
    "added far ahead, then unpinned": (OPTION_A, (START, {f"dentist@{LATER}": {"start": f"{LATER} 14:00", "end": f"{LATER} 15:00", **LOOSE}},
                                                  event("dentist", f"{LATER} 14:00", fixed=True)), (f"{WED} 12:00", {})),
    "unpinned, nothing in the way": (OPTION_A, (START, {f"sleep@{MON}": LOOSE}), (f"{MON} 12:00", {})),
    "unpinned sleep, work past bedtime": (OPTION_A, (START, {f"sleep@{MON}": LOOSE}), (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 23:00"}})),
    "unpinned, no room within three hours": (OPTION_A, (START, {f"sleep@{MON}": LOOSE}), (f"{MON} 16:00", {f"work@{MON}": {"end": f"{TUE} 02:00"}})),
    "unpinned and moved": (OPTION_A, (START, {f"group@{THU}": to(THU, "20:00", "22:00", pinned=False)}), (f"{THU} 12:00", {})),
    "pinned again": (OPTION_A, (START, {f"sleep@{MON}": LOOSE}), (f"{MON} 12:00", {f"sleep@{MON}": {"pinned": True}})),
}
ONE_OFFS = {
    "during work": (OPTION_A, (f"{MON} 08:00", {}, event("dentist", f"{TUE} 14:00", before="20m", after="20m", fixed=True)), (f"{TUE} 14:30", {})),
    "into the start of work": (OPTION_A, (f"{MON} 08:00", {}, event("dentist", f"{TUE} 07:00", 90, fixed=True)), (f"{TUE} 07:10", {})),
    "covering a fixed one": (OPTION_A, (f"{MON} 08:00", {}, event("concert", f"{TUE} 19:00", 180, fixed=True)), (f"{TUE} 19:30", {})),
    "two at once": (OPTION_A, (f"{MON} 08:00", {}, event("dentist", f"{WED} 17:00", fixed=True), event("parcel", f"{WED} 17:30", fixed=True))),
    "running late": (OPTION_A, (f"{MON} 08:00", {}, event("drinks", f"{TUE} 18:00", fixed=True)), (f"{TUE} 18:30", {f"drinks@{TUE}": {"end": f"{TUE} 20:30"}})),
    "when possible, unimportant": (OPTION_A, (f"{MON} 08:00", {}, event("errand", f"{MON} 08:00", slide="7d", priority=5))),
    "when possible, important": (OPTION_A, (f"{MON} 08:00", {}, event("errand", f"{MON} 08:00", slide="7d", before="20m", priority=100)), (f"{MON} 16:35", {})),
    "when possible, but it isn't": (OPTION_A, (f"{MON} 08:00", {}, event("errand", f"{MON} 09:00", 300, slide="4h", priority=100)), (f"{MON} 20:00", {})),
    "both kinds, then late": (TIGHT, (f"{MON} 12:00", {}, event("parcel", f"{MON} 17:45", 30, fixed=True), event("errand", f"{MON} 12:00", 45, slide="7d", priority=70)),
                              (f"{MON} 16:30", {f"work@{MON}": {"end": f"{MON} 17:20"}})),
}
CROWDED = {
    "a full evening": (TIGHT, (f"{MON} 08:00", {}, event("piano", "Tue 19:00", 45, slide="1h", priority=50))),
    "two that never move at once": (plus(TIGHT, event("choir", "Tue 20:00", 150, fixed=True)),),
    "one that never moves with travel": (plus(TIGHT, event("choir", "Thu 18:30", before="45m", after="45m", fixed=True)),),
}
MIDNIGHT = {
    "a late week": (OWLS,),
    "film missed": (OWLS, (f"{TUE} 00:10", {f"film@{MON}": MISSED})),
    "film runs on": (OWLS, (f"{MON} 23:55", {f"film@{MON}": {"end": f"{TUE} 01:30"}})),
    "a party over midnight": (OWLS, (f"{MON} 12:00", {}, event("party", f"{TUE} 23:00", 180, before="30m", after="30m", fixed=True)), (f"{WED} 00:30", {})),
}
LAUNDRY = event("laundry", f"{MON} 16:00", 120, slide="7d", priority=50)
def folding(after=f"laundry@{MON}", when=f"{MON} 16:00", minutes=30, **fields):
    return event("folding", when, minutes, **{"slide": "7d", "priority": 40, "follows": after, **fields})


AFTER = {
    "after an added one": (OPTION_A, (f"{MON} 16:00", {}, LAUNDRY, folding())),
    "after one that runs late": (OPTION_A, (f"{MON} 16:00", {}, LAUNDRY, folding(priority=90)), (f"{WED} 12:00", {})),
    "after a weekly one": (OPTION_A, (f"{MON} 08:00", {}, folding(f"call@{MON}", f"{MON} 20:00", before="10m"))),
    "after one that never moves": (OPTION_A, (f"{MON} 08:00", {}, folding(f"chess@{TUE}", f"{TUE} 21:00", priority=100))),
    "after the one that's on": (OPTION_A, (f"{MON} 09:00", {}, folding(f"work@{MON}", f"{MON} 16:30")), (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 19:00"}})),
    "after one that's missed": (OPTION_A, (f"{MON} 08:00", {}, folding(f"judo@{MON}", f"{MON} 18:15")), (f"{MON} 18:30", {f"judo@{MON}": MISSED})),
    "after one that's cancelled": (OPTION_A, (f"{MON} 08:00", {}, folding(f"judo@{MON}", f"{MON} 18:15")), (f"{MON} 12:00", {f"judo@{MON}": CANCELLED})),
    "after one that's pinned elsewhere": (OPTION_A, (f"{MON} 08:00", {}, folding(f"judo@{MON}", f"{MON} 18:15")),
                                          (f"{MON} 12:00", {f"judo@{MON}": to(THU, "16:45", "18:15", pinned=True)})),
    "after one, itself after another": (OPTION_A, (f"{MON} 16:00", {}, event("ironing", f"{MON} 16:00", 45, slide="7d", priority=100, follows=f"folding@{MON}"),
                                                   folding(priority=5), LAUNDRY)),
    "after one that shrinks": (TIGHT, (f"{MON} 08:00", {}, folding(f"judo@{WED}", f"{WED} 19:30", priority=100)),
                               (f"{WED} 16:00", {f"work@{WED}": {"end": f"{WED} 19:00"}})),
    "after one far ahead": (OPTION_A, (START, {}, event("trip", f"{LATER} 10:00", 300, slide="2d", priority=50), folding(f"trip@{LATER}", f"{LATER} 15:00")), (f"{WED} 12:00", {})),
    "then dragged elsewhere": (OPTION_A, (f"{MON} 16:00", {}, LAUNDRY, folding()), (f"{MON} 16:10", {f"folding@{MON}": to(MON, "19:00", "19:30")})),
    "then done later": (OPTION_A, (f"{MON} 16:00", {}, LAUNDRY, folding()), (f"{MON} 16:10", {f"folding@{MON}": MISSED}), (f"{TUE} 12:00", {})),
}
SCENARIOS = LATE | MISSES | PINS | MOVED | ONE_OFFS | CROWDED | MIDNIGHT | AFTER


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_plan_keeps_the_rules(name):
    play(*SCENARIOS[name])


@pytest.mark.parametrize("desiderata", [OPTION_A, TIGHT, OWLS], ids=["option-a", "tight", "owls"])
@pytest.mark.parametrize("seed", range(5))
def test_a_week_of_random_edits_keeps_the_rules(desiderata, seed, tmp_path):
    """Each plan goes through the file too, as it does in the app."""
    rnd, now, live = random.Random(seed), clock(START), []
    for step in range(12):
        out = plan(desiderata, live, fmt(now))
        assert broken_rules(desiderata, live, fmt(now), out) == [], f"step {step}"
        assert saved(out, tmp_path) == by_id(out)
        now += rnd.choice([45, 200, 500, 900])
        live = copy.deepcopy(out)
        started = [e for e in live if happened(e) and clock(e["start"]) <= now]
        coming = [e for e in live if happened(e) and now < clock(e["start"]) < now + 2880]
        kind = rnd.choice(["late", "late", "miss", "skip", "cancel", "pin", "unpin", "move", "move", "one-off", "errand"])
        if kind == "late":
            started[-1]["end"] = fmt(max(clock(started[-1]["end"]) + rnd.choice([-15, 30, 60, 150]), clock(started[-1]["start"]) + 5))
        elif kind == "miss":
            started[-1]["happened"] = False
        elif kind == "skip":
            rnd.choice(coming)["happened"] = False
        elif kind == "cancel":
            rnd.choice(coming).update(CANCELLED)
        elif kind == "pin":
            rnd.choice(coming)["pinned"] = True
        elif kind == "unpin":
            rnd.choice(coming)["pinned"] = False
        elif kind == "move":
            e, by = rnd.choice(coming), rnd.choice([-60, 45, 150, 1440, 4000])
            if clock(e["start"]) + by > now:
                e.update(start=fmt(clock(e["start"]) + by), end=fmt(clock(e["end"]) + by))
                e.update(wanted_start=e["start"], wanted_end=e["end"])
                if e["id"].split("@")[0] in {x["name"] for x in desiderata["event"] if x.get("fixed")} and e.get("pinned") is not False:
                    e["pinned"] = True  # what's pinned stays pinned where it's put
        else:
            how = {"fixed": True} if kind == "one-off" else {"slide": "2d", "priority": rnd.randint(1, 100)}
            desiderata = plus(desiderata, event(f"{kind}{step}", fmt(now + rnd.randrange(5, 2000, 5)), 40, before="10m", **how))


# ---- The checker itself

WEEK = {"event": [
    event("work", "weekdays 09:00", 480, before="30m", fixed=True),
    event("judo", "daily 18:00", 90, min_minutes=60, slide="3h", before="15m", after="30m", gap="20h", priority=60),
    event("read", "daily 20:30", 60, slide="1h", priority=20),
    event("tea", f"{WED} 21:30", 20, slide="2h", priority=10, follows=f"read@{WED}")]}
DENTIST = event("dentist", f"{TUE} 10:00", fixed=True)
NOW = f"{MON} 12:00"


def span(day, start, end, **fields):
    return {"start": f"{day} {start}", "end": f"{day} {end}", **fields}


@pytest.fixture(scope="module")
def good():
    """(live, a plan with nothing wrong with it): everything at its time. Not from the solver, so these test only the checker."""
    today = at(START) // 1440
    ideal = [{"id": id, "start": start, "end": fmt(clock(start) + w["full"])} for id, w in wanted(WEEK, today, today + 14).items()
             for start in [f"{id.split('@')[1]} {w['ideal'] % 1440 // 60:02}:{w['ideal'] % 60:02}"]]
    return ideal, copy.deepcopy(ideal)


@pytest.mark.parametrize("rule, live_changes, plan_changes", [
    ("kept", {}, {f"work@{MON}": span(MON, "09:00", "16:00")}),
    ("kept", {f"read@{WED}": span(WED, "21:00", "22:00", pinned=True)}, {}),
    ("kept", {f"work@{MON}": {"end": f"{MON} 17:10"}}, {f"work@{MON}": None}),
    ("miss forgotten", {f"work@{TUE}": MISSED}, {}),
    ("miss forgotten", {f"judo@{WED}": CANCELLED}, {f"judo@{WED}": span(WED, "20:00", "21:30")}),
    ("missing", {}, {f"judo@{WED}": None}),
    ("missing", {}, {f"work@{WED}": None}),
    ("not wanted", {}, {"nap@2026-12-16": span(WED, "14:00", "14:20")}),
    ("invented miss", {}, {f"judo@{WED}": MISSED}),
    ("never moves", {}, {f"work@{TUE}": span(TUE, "08:30", "16:30")}),
    ("never moves", {}, {f"work@{TUE}": span(TUE, "09:00", "16:30")}),
    ("in the past", {}, {f"judo@{MON}": span(MON, "12:10", "13:40")}),   # leaving for it at 11:55
    ("slide", {}, {f"read@{WED}": span(WED, "21:31", "22:31")}),
    ("length", {}, {f"judo@{WED}": span(WED, "18:00", "18:59")}),
    ("length", {}, {f"judo@{WED}": span(WED, "18:00", "19:31")}),
    ("missed slot", {f"judo@{MON}": MISSED}, {f"judo@{MON}": span(MON, "19:00", "20:00")}),
    ("overlap", {}, {f"read@{WED}": span(WED, "19:59", "20:59")}),      # on the way home from judo
    ("overlap", {}, {f"judo@{WED}": span(WED, "17:14", "18:44")}),       # leaving for judo during work
    ("overlap", {f"work@{MON}": {"end": f"{MON} 17:50"}}, {f"work@{MON}": {"end": f"{MON} 17:50"}}),
    ("dropped for nothing", {}, {f"work@{TUE}": "unplaced"}),
    ("gap", {}, {f"judo@{TUE}": span(TUE, "20:30", "22:00"), f"read@{TUE}": "unplaced", f"judo@{WED}": span(WED, "16:29", "17:29"), f"work@{WED}": "unplaced"}),
    ("wish forgotten", {f"read@{WED}": to(WED, "21:00", "22:00")}, {}),
    ("unpinning forgotten", {f"work@{WED}": LOOSE}, {}),
    ("slide", {f"work@{WED}": LOOSE}, {f"work@{WED}": span(WED, "05:59", "13:59", pinned=False)}),
    ("too early", {}, {f"tea@{WED}": span(WED, "20:30", "20:50")}),
    ("too early", {}, {f"read@{WED}": "unplaced"}),
    ("slide", {}, {f"tea@{WED}": span(WED, "23:31", "23:51")}),
    ("malformed", {}, {f"judo@{WED}": span(WED, "18:00", "17:00")}),
    ("malformed", {}, {f"judo@{WED}": {"start": f"{WED}T18:00"}}),
])
def test_the_checker_objects_to_a_broken_plan(good, rule, live_changes, plan_changes):
    live, out = good
    assert broken_rules(WEEK, live, NOW, out) == []
    broken = {**by_id(out)}
    for id, change in plan_changes.items():
        broken[id] = {"id": id, "unplaced": True} if change == "unplaced" else {**broken.get(id, {"id": id}), **change} if change else None
    said = broken_rules(WEEK, edit(live, live_changes), NOW, [e for e in broken.values() if e])
    assert rule in {line.split(":")[0] for line in said}, said


def test_the_checker_objects_to_a_duplicate(good):
    live, out = good
    assert broken_rules(WEEK, live, NOW, out + out[-1:])[0].startswith("twice")


def test_the_checker_objects_to_a_gap_with_a_session_already_done(good):
    live, out = good
    now = f"{TUE} 08:00"
    live = edit(live, {f"judo@{MON}": span(MON, "20:00", "21:30"), f"read@{MON}": MISSED})
    early = edit(live, {f"judo@{TUE}": span(TUE, "15:30", "17:00"), f"work@{TUE}": MISSED, f"read@{MON}": {}})
    assert any(line.startswith("gap") for line in broken_rules(WEEK, live, now, early))


def test_the_checker_remembers_slots_missed_in_earlier_solves(good):
    live, out = good
    assert broken_rules(WEEK, live, NOW, out, missed_slots=[(f"judo@{WED}", f"{WED} 18:00", f"{WED} 19:30")])[0].startswith("missed slot")


def test_the_checker_allows_a_set_time_one_off_to_overlap_work_but_not_the_judo(good):
    live, out = good
    booked = {"id": f"dentist@{TUE}", **span(TUE, "10:00", "11:00")}
    assert broken_rules(plus(WEEK, DENTIST), live, NOW, out + [booked]) == []
    without_work = [e for e in out if e["id"] != f"work@{TUE}"] + [{"id": f"work@{TUE}", "unplaced": True}, booked]
    assert broken_rules(plus(WEEK, DENTIST), live, NOW, without_work) == [f"dropped for nothing: work@{TUE}"]
    over_judo = event("dentist", f"{TUE} 18:30", fixed=True)
    said = broken_rules(plus(WEEK, over_judo), live, NOW, out + [{"id": f"dentist@{TUE}", **span(TUE, "18:30", "19:30")}])
    assert [line.split(":")[0] for line in said] == ["overlap"]


@pytest.mark.parametrize("priority", [1, 2, 60])
def test_whatever_waited_moves_up_when_time_frees_up(priority):
    """Even at the lowest priority: being sooner is worth more than staying put."""
    week = {"event": [event("puzzle", f"{MON} 09:00", priority=40, slide="7d"), event("letters", f"{MON} 09:00", 30, priority=20, slide="7d"),
                      event("stretch", f"{MON} 09:00", 15, priority=priority, slide="7d")]}
    live = [{"id": f"puzzle@{MON}", **span(MON, "09:00", "09:35")}, {"id": f"letters@{MON}", **span(MON, "10:00", "10:30")},
            {"id": f"stretch@{MON}", **span(MON, "10:30", "10:45")}]
    out = by_id(plan(week, live, f"{MON} 09:10"))
    assert sorted(out[f"{name}@{MON}"]["start"] for name in ("letters", "stretch"))[0] == f"{MON} 09:35"
    assert max(out[f"{name}@{MON}"]["end"] for name in ("letters", "stretch")) == f"{MON} 10:20"


def test_the_cost_is_the_documented_one(good):
    live, out = good
    assert cost(WEEK, live, NOW, out) == 0
    changed = edit(out, {f"judo@{WED}": span(WED, "18:10", "19:25"), f"read@{THU}": span(THU, "20:25", "21:25")})
    changed = [{"id": e["id"], "unplaced": True} if e["id"] == f"read@{FRI}" else e for e in changed]
    assert cost(WEEK, live, NOW, changed) == 2 * 60 * (10 + 2 * 15) + 10 + 2 * 20 * 5 + 5 + 2 * 20 * 20000
    early = edit(out, {f"read@{WED}": span(WED, "20:20", "21:20"), f"tea@{WED}": span(WED, "21:25", "21:45")})  # 5 min after it, and still not late
    assert cost(WEEK, live, NOW, early) == 2 * 20 * 10 + 10 + 5
    late = edit(out, {f"tea@{WED}": span(WED, "21:40", "22:00")})
    assert cost(WEEK, live, NOW, late) == 2 * 10 * 10 + 10


# ---- How good the plan is

COSTED = ["work an hour late", "work into the evening", "work past bedtime", "tight: work an hour late", "judo missed", "judo cancelled ahead",
          "when possible, important", "covering a fixed one", "film missed"]


def test_plans_are_as_cheap_as_they_were():
    """Only the cost and what was dropped are recorded: another plan that's as good is fine."""
    found = {}
    for name in COSTED:
        *given, out = play(*SCENARIOS[name])
        found[name] = {"cost": cost(*given, out), "dropped": dropped(out)}
    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(found, indent=1) + "\n")
    recorded = json.loads(GOLDEN.read_text())
    worse = {name: f"{recorded.get(name)} -> {now}" for name, now in found.items()
             if name not in recorded or now["cost"] > recorded[name]["cost"] or now["dropped"] != recorded[name]["dropped"]}
    assert worse == {}
    assert set(recorded) == set(found)


SLEEP = event("sleep", "daily 22:00", 540, fixed=True)


@pytest.mark.parametrize("flip", [False, True])
def test_the_more_important_event_is_the_one_kept(flip):
    rivals = [event("low", "Tue 18:00", priority=30), event("high", "Tue 18:30", priority=60)]
    out = by_id(plan({"event": rivals[::-1] if flip else rivals}, [], START))
    assert happened(out[f"high@{TUE}"]) and not happened(out[f"low@{TUE}"])


@pytest.mark.parametrize("flip", [False, True])
def test_the_less_important_event_is_the_one_moved(flip):
    rivals = [event("low", "Tue 18:00", slide="3h", priority=30), event("high", "Tue 18:30", slide="3h", priority=60)]
    out = by_id(plan({"event": rivals[::-1] if flip else rivals}, [], START))
    assert out[f"high@{TUE}"]["start"] == f"{TUE} 18:30"
    assert happened(out[f"low@{TUE}"])


def test_what_never_moves_beats_any_priority():
    out = by_id(plan({"event": [event("top", "Tue 18:00", priority=100), event("class", "Tue 18:30", fixed=True)]}, [], START))
    assert happened(out[f"class@{TUE}"]) and not happened(out[f"top@{TUE}"])


def test_an_event_is_moved_rather_than_dropped_however_far():
    busy = [event(f"busy{i}", f"{d} 07:00", 900, fixed=True) for i, d in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri"))]
    out = by_id(plan({"event": [SLEEP, *busy, event("errand", "Mon 12:00", slide="6d", priority=1)]}, [], START))
    assert out[f"errand@{MON}"]["start"][:10] in (SAT, SUN)


def test_an_event_moves_a_little_rather_than_shrink_a_lot_and_shrinks_rather_than_vanish():
    judo = event("judo", "Mon 18:00", 90, min_minutes=30, slide="1h", priority=60)
    meeting = event("meeting", "Mon 17:00", 90, fixed=True)
    roomy = by_id(plan({"event": [meeting, judo]}, [], START))[f"judo@{MON}"]
    assert clock(roomy["end"]) - clock(roomy["start"]) == 90
    squeezed = by_id(plan({"event": [meeting, judo, event("show", "Mon 19:15", 180, fixed=True)]}, [], START))[f"judo@{MON}"]
    assert (squeezed["start"], squeezed["end"]) == (f"{MON} 18:30", f"{MON} 19:15")


@pytest.mark.parametrize("last", ["10:00", "13:00"])
def test_between_equals_the_last_plan_stands(last):
    desiderata = {"event": [event("lunch", "Mon 11:00", 120, fixed=True), event("call", "Mon 11:30", 60, slide="3h", priority=50)]}
    live = edit(plan(desiderata, [], START), {f"call@{MON}": span(MON, last, f"{int(last[:2]) + 1}:00")})
    # 10:00 and 13:00 are 90 minutes away either side
    assert by_id(plan(desiderata, live, START))[f"call@{MON}"]["start"] == f"{MON} {last}"


# ---- One that comes after another

def day_of(*events, now=f"{MON} 17:00", live=()):
    """Every evening is free from 17:00 to 22:00."""
    desiderata = {"event": [SLEEP, event("work", "daily 08:00", 540, fixed=True), *events]}
    out = plan(desiderata, list(live), now)
    assert broken_rules(desiderata, list(live), now, out) == []
    return by_id(out)


def spans(out, *names):
    return [(out[f"{n}@{MON}"]["start"], out[f"{n}@{MON}"]["end"]) if happened(out[f"{n}@{MON}"]) else None for n in names]


FIRST = event("laundry", f"{MON} 17:00", 120, slide="7d", priority=50)
THEN = event("folding", f"{MON} 17:00", 30, slide="7d", priority=40, follows=f"laundry@{MON}")


def test_a_short_event_no_longer_cuts_in_when_it_comes_after():
    """Waiting costs its priority for each minute, so alone, the short one goes first though it matters less."""
    alone = {k: v for k, v in THEN.items() if k != "follows"}
    assert spans(day_of(FIRST, alone), "folding", "laundry") == [(f"{MON} 17:00", f"{MON} 17:30"), (f"{MON} 17:30", f"{MON} 19:30")]
    assert spans(day_of(FIRST, THEN), "laundry", "folding") == [(f"{MON} 17:00", f"{MON} 19:00"), (f"{MON} 19:00", f"{MON} 19:30")]


@pytest.mark.parametrize("priority", [1, 40, 100])
@pytest.mark.parametrize("flip", [False, True], ids=["", "written first"])
def test_what_comes_after_goes_right_after_and_leaves_the_other_where_it_was(priority, flip):
    supper = event("supper", "Mon 19:00", slide="2h", priority=30)
    alone, two = day_of(supper), [supper, {**THEN, "priority": priority, "follows": f"supper@{MON}", "when": [f"{MON} 20:00"]}]
    out = day_of(*(two[::-1] if flip else two))
    assert out[f"supper@{MON}"] == alone[f"supper@{MON}"]
    assert spans(out, "folding") == [(f"{MON} 20:00", f"{MON} 20:30")]


def test_it_goes_right_after_one_that_had_to_go_earlier_than_usual():
    supper, visit = event("supper", "Mon 20:00", slide="2h", priority=30), event("visit", f"{MON} 19:30", 150, fixed=True)
    out = day_of(supper, visit, {**THEN, "follows": f"supper@{MON}", "when": [f"{MON} 21:00"]})
    assert spans(out, "supper", "folding") == [(f"{MON} 18:00", f"{MON} 19:00"), (f"{MON} 19:00", f"{MON} 19:30")]


def test_it_follows_when_the_other_runs_long_or_is_done_later():
    live = list(day_of(FIRST, THEN).values())
    long = edit(live, {f"laundry@{MON}": {"end": f"{MON} 19:45"}})
    assert spans(day_of(FIRST, THEN, now=f"{MON} 18:00", live=long), "folding") == [(f"{MON} 19:45", f"{MON} 20:15")]
    later = edit(live, {f"laundry@{MON}": MISSED})
    assert spans(day_of(FIRST, THEN, now=f"{MON} 18:00", live=later), "laundry", "folding") == [
        (f"{MON} 19:00", f"{MON} 21:00"), (f"{MON} 21:00", f"{MON} 21:30")]


@pytest.mark.parametrize("ends, starts", [("19:00", "19:15"), ("19:30", "19:45")], ids=["on the way", "the first one runs late"])
def test_you_only_leave_for_it_once_the_other_one_is_over(ends, starts):
    first, then = FIRST, {**THEN, "before": "15m"}
    live = edit(list(day_of(first, then).values()), {f"laundry@{MON}": {"end": f"{MON} {ends}"}})
    assert day_of(first, then, now=f"{MON} 19:05", live=live)[f"folding@{MON}"]["start"] == f"{MON} {starts}"


def test_the_travel_of_both_comes_between():
    out = day_of({**FIRST, "after": "20m"}, {**THEN, "before": "15m"})
    assert spans(out, "folding") == [(f"{MON} 19:35", f"{MON} 20:05")]


def test_it_waits_at_most_as_long_as_it_can():
    visit, first = event("visit", f"{MON} 19:00", 60, fixed=True), {**FIRST, "slide": 0}
    assert spans(day_of(first, visit, {**THEN, "slide": "1h"}), "folding") == [(f"{MON} 20:00", f"{MON} 20:30")]
    assert spans(day_of(first, visit, {**THEN, "slide": "59m"}), "folding") == [None]


def test_when_the_other_one_is_off_it_goes_by_its_own_time():
    live = edit(list(day_of(FIRST, THEN).values()), {f"laundry@{MON}": CANCELLED})
    assert spans(day_of(FIRST, THEN, now=f"{MON} 17:30", live=live), "folding") == [(f"{MON} 17:30", f"{MON} 18:00")]
    assert spans(day_of(THEN, now=f"{MON} 17:30", live=live), "folding") == [(f"{MON} 17:30", f"{MON} 18:00")]  # deleted


def test_when_the_other_one_doesnt_fit_neither_does_it():
    """However little that one matters: it isn't dropped to do this sooner."""
    huge = {**FIRST, "minutes": 600, "priority": 1}
    assert spans(day_of(huge, {**THEN, "priority": 100}), "laundry", "folding") == [None, None]


def test_events_that_come_after_each_other_in_a_circle_are_refused():
    with pytest.raises((ValueError, RuntimeError), match="comes after itself"):
        plan({"event": [SLEEP, {**FIRST, "follows": f"folding@{MON}"}, THEN]}, [], START)


# ---- live.toml

def saved(entries, folder):
    write(entries, folder / "live.toml", clock(NOW))
    return by_id(tomllib.loads((folder / "live.toml").read_text())["entry"])


def through_the_file(name, folder):
    """Plan for an event of this name, save, read back, miss it, plan and save again."""
    desiderata, id = {"event": [SLEEP, event(name, "Mon 18:00", slide="1d", priority=50)]}, f"{name}@{MON}"
    out = plan(desiderata, [], START)
    assert saved(out, folder) == by_id(out)
    live = edit(list(saved(out, folder).values()), {id: MISSED})
    assert saved(live, folder) == by_id(live)
    again = plan(desiderata, live, f"{MON} 19:30")
    assert saved(again, folder) == by_id(again)
    assert broken_rules(desiderata, live, f"{MON} 19:30", again) == []


@pytest.mark.parametrize("name", ["café", "ヨガ", "run 🏃", "a # b = [c]", "back\\slash", "7am", "x.y"])
def test_a_plan_reads_back_as_it_was_written(name, tmp_path):
    through_the_file(name, tmp_path)


@pytest.mark.parametrize("name", ["tutor's call", "piano\u00a0class", 'the "big" one'])
def test_a_name_with_quotes_or_odd_spaces_reads_back(name, tmp_path):
    through_the_file(name, tmp_path)


def test_every_kind_of_entry_reads_back(tmp_path):
    *_, out = play(OPTION_A, (f"{MON} 08:00", {f"yoga@{SUN}": {"pinned": True}, f"group@{THU}": MISSED, f"judo@{MON}": CANCELLED}, event("concert", f"{TUE} 19:00", 180, fixed=True)))
    assert {"pinned", "happened", "cancelled", "unplaced"} <= {key for e in out for key in e}
    assert saved(out, tmp_path) == by_id(out)


# ---- Pinned, or only wanted there

def test_a_moved_event_stays_where_its_wanted_until_something_needs_the_time():
    moved = {f"call@{MON}": to(MON, "20:30", "21:30")}
    quiet = by_id(play(OPTION_A, (START, moved), (f"{MON} 12:00", {}))[-1])
    assert quiet[f"call@{MON}"]["start"] == f"{MON} 20:30"
    assert quiet[f"call@{WED}"]["start"] == f"{WED} 18:00"  # only that day
    late = by_id(play(OPTION_A, (START, moved), (f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 21:00"}}))[-1])
    assert late[f"call@{MON}"]["start"] == f"{MON} 21:00"  # as near as there's room


def test_unpinning_one_night_lets_only_that_one_move():
    late = {f"work@{MON}": {"end": f"{MON} 22:20"}}  # nine hours still fit before leaving for work
    pinned = by_id(play(OPTION_A, (START, {}), (f"{MON} 16:00", late))[-1])
    assert pinned[f"sleep@{MON}"]["start"] == f"{MON} 22:00"
    loose = by_id(play(OPTION_A, (START, {f"sleep@{MON}": LOOSE}), (f"{MON} 16:00", late))[-1])
    assert loose[f"sleep@{MON}"]["start"] == f"{MON} 22:20" and loose[f"sleep@{MON}"]["pinned"] is False
    assert loose[f"sleep@{TUE}"] == pinned[f"sleep@{TUE}"]


def test_a_moved_event_that_found_no_room_keeps_trying_near_where_its_wanted():
    """Also once its own day is long past."""
    wish = {"wanted_start": f"{SAT} 19:00", "wanted_end": f"{SAT} 20:00"}
    before = {"event": [SLEEP, event("call", "Mon 19:00", slide="2h", priority=50)]}
    live, now = [{"id": f"call@{MON}", "unplaced": True, **wish}], f"{FRI} 12:00"
    out = plan(before, live, now)
    assert broken_rules(before, live, now, out) == []
    assert by_id(out)[f"call@{MON}"] == {"id": f"call@{MON}", "start": f"{SAT} 19:00", "end": f"{SAT} 20:00", **wish}


# ---- Once bugs

@pytest.mark.parametrize("now, later, change", [
    (f"{MON} 12:00", f"{MON} 12:00", {}),
    (f"{MON} 12:00", f"{MON} 16:00", {f"work@{MON}": {"end": f"{MON} 16:35"}}),
    (f"{MON} 16:50", f"{MON} 16:50", {f"tidying@{SAT}": {"pinned": True}}),
], ids=["no edit", "work ends", "missed, then a pin"])
def test_a_skipped_event_never_returns_to_its_slot(now, later, change, tmp_path):
    id, live = f"judo@{MON}", plan(OPTION_A, [], START)
    slot = (id, by_id(live)[id]["start"], by_id(live)[id]["end"])
    live = edit(live, {id: MISSED})
    for now, change in [(now, change), (later, {}), (later, {})]:
        out = plan(OPTION_A, live, now)
        assert broken_rules(OPTION_A, live, now, out, missed_slots=[slot]) == []
        live = edit(list(saved(out, tmp_path).values()), change)


def drinks_moved_to(start, end):
    """Tuesday 19:00 drinks have begun; at 19:10 the user says when they really did."""
    return play(OPTION_A, (f"{MON} 08:00", {}, event("drinks", f"{TUE} 19:00", fixed=True)),
                (f"{TUE} 19:10", {f"drinks@{TUE}": span(TUE, start, end, pinned=True)}))[-1]


def test_a_one_off_that_began_earlier_and_ran_long_leaves_what_it_overlaps():
    assert by_id(drinks_moved_to("18:50", "20:30"))[f"chess@{TUE}"] == {"id": f"chess@{TUE}", **span(TUE, "20:00", "21:00")}


def test_a_one_off_that_begins_later_leaves_what_it_overlaps():
    assert by_id(drinks_moved_to("19:30", "20:30"))[f"chess@{TUE}"] == {"id": f"chess@{TUE}", **span(TUE, "20:00", "21:00")}


@pytest.mark.parametrize("start, end, id", [
    ("14:00", "15:00", f"work@{TUE}"), ("07:15", "08:30", f"work@{TUE}"), ("16:00", "17:00", f"work@{TUE}"), ("19:30", "20:30", f"chess@{TUE}"),
], ids=["inside", "over its start", "over its end", "the evening"])
def test_a_pin_over_an_event_that_never_moves_leaves_the_rest_of_it(start, end, id):
    pin = {f"tutor@{TUE}": span(TUE, start, end, pinned=True)}
    as_wanted = by_id(plan(OPTION_A, [], START))[id]
    for steps in [((f"{MON} 08:00", pin),), ((f"{MON} 08:00", pin), (f"{TUE} {start}", {}))]:  # before it begins, and once it has
        assert by_id(play(OPTION_A, *steps)[-1])[id] == as_wanted


@pytest.mark.parametrize("before", [
    [event("judo", "Mon 16:45", gap="20h", slide="1h", priority=50)],
    [event("judo", "Mon 16:45", after="2h", priority=50), event("call", "Mon 19:00", slide="2h", priority=50)],
], ids=["time apart", "travel home"])
def test_a_session_done_still_counts_after_its_day_changes(before):
    live = plan({"event": before}, [], START)
    after, now = {"event": [{**before[0], "when": ["Tue 10:00"]}, *before[1:]]}, f"{MON} 17:50"
    assert broken_rules(after, live, now, plan(after, live, now)) == []


def test_a_postponed_event_is_never_silently_gone():
    before = {"event": [SLEEP, event("errand", "Mon 10:00", slide="6d", priority=50)]}
    after = {"event": [SLEEP, event("errand", "Mon 10:00", slide="1h", priority=50)]}
    live = edit(plan(before, [], START), {f"errand@{MON}": span(SAT, "10:00", "11:00")})
    assert broken_rules(after, live, f"{THU} 12:00", plan(after, live, f"{THU} 12:00")) == []
