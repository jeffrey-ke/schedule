"""Scenarios on Option A (tests/fixtures/option-a.toml, an example week).

The week of Mon 2026-12-14 to Sun 2026-12-20, then the following week.
"""
import pathlib, tomllib
from datetime import date
import pytest
from solve import clock, expand, minutes, solve, write

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "option-a.toml"
MON, TUE, WED, FRI, SUN, NEXT_MON = "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-18", "2026-12-20", "2026-12-21"


@pytest.fixture
def des():
    return tomllib.loads(FIXTURE.read_text())


def by_id(entries):
    return {e["id"]: e for e in entries}


def edit(entries, id, **changes):
    return [dict(e, **changes) if e["id"] == id else e for e in entries]


def at(day, hm):
    return clock(f"{day} {hm}")


def assert_no_overlaps(entries):
    spans = sorted((clock(e["start"]), clock(e["end"]), e["id"]) for e in entries
                   if "start" in e and e.get("happened", True))
    for (s1, e1, a), (s2, e2, b) in zip(spans, spans[1:]):
        assert e1 <= s2, f"{a} overlaps {b}"


@pytest.fixture
def fresh(des):
    return solve(des, [], at(MON, "00:00"))


def test_fresh_start_puts_everything_at_its_ideal_time(des, fresh):
    ideal = {o["id"]: o["ideal"] for o in expand(des, date(2026, 12, 1), date(2027, 1, 31))}
    for e in fresh:
        assert clock(e["start"]) == ideal[e["id"]], e["id"]
    assert f"judo@{NEXT_MON}" in by_id(fresh)  # it plans past the end of the week
    assert_no_overlaps(fresh)


def test_work_running_late_pushes_judo_and_slides_the_call(des, fresh):
    live = edit(fresh, f"work@{MON}", end=f"{MON} 17:30")
    plan = by_id(solve(des, live, at(MON, "16:00")))
    assert plan[f"work@{MON}"]["end"] == f"{MON} 17:30"
    assert (plan[f"judo@{MON}"]["start"], plan[f"judo@{MON}"]["end"]) == (f"{MON} 17:45", f"{MON} 19:15")
    assert plan[f"call@{MON}"]["start"] == f"{MON} 19:45"
    assert_no_overlaps(plan.values())


def test_resolving_with_no_new_input_changes_nothing(des, fresh):
    live = solve(des, edit(fresh, f"work@{MON}", end=f"{MON} 17:30"), at(MON, "16:00"))
    assert solve(des, live, at(MON, "16:00")) == live


def test_the_past_is_never_edited(des, fresh):
    now = at(WED, "12:00")
    live = edit(edit(fresh, f"judo@{TUE}", happened=False), f"work@{MON}", end=f"{MON} 17:00")
    after = by_id(solve(des, live, now))
    for e in live:
        if clock(e["start"]) < now and e.get("happened", True):
            assert after[e["id"]] == e


def test_missed_judo_is_made_up_later(des, fresh):
    plan = by_id(solve(des, edit(fresh, f"judo@{MON}", happened=False), at(MON, "22:00")))
    judos = sorted(clock(e["start"]) for id, e in plan.items() if id.startswith("judo@") and "start" in e)
    assert clock(plan[f"judo@{MON}"]["start"]) >= at(TUE, "00:00")
    assert all(b - a >= 20 * 60 for a, b in zip(judos, judos[1:]))  # the 20h gap holds
    assert_no_overlaps(plan.values())


def test_missed_judo_current_tradeoff(des, fresh):
    """Snapshot of what today's weights choose. Update it on purpose when the weights change."""
    plan = by_id(solve(des, edit(fresh, f"judo@{MON}", happened=False), at(MON, "22:00")))
    assert (plan[f"judo@{MON}"]["start"], plan[f"judo@{MON}"]["end"]) == (f"{WED} 16:45", f"{WED} 17:45")
    assert plan[f"yoga@{WED}"]["start"] == "2026-12-17 16:30"
    assert plan[f"call@{WED}"]["start"] == f"{WED} 18:15"
    assert plan[f"supper@{WED}"]["start"] == f"{WED} 19:15"


def test_missed_sunday_yoga_is_made_up_the_next_week(des, fresh):
    live = solve(des, fresh, at(SUN, "09:00"))
    plan = by_id(solve(des, edit(live, f"yoga@{SUN}", happened=False), at(SUN, "22:00")))
    start = clock(plan[f"yoga@{SUN}"]["start"])
    assert at(NEXT_MON, "00:00") <= start <= at(SUN, "10:00") + 3 * 1440  # next week, within its 3-day slide
    assert_no_overlaps(plan.values())


def test_a_miss_or_pin_belongs_to_one_day_only(des, fresh):
    live = edit(fresh, f"chess@{TUE}", happened=False)
    live = edit(live, f"yoga@{SUN}", start=f"{SUN} 13:00", end=f"{SUN} 14:00", pinned=True)
    plan = by_id(solve(des, live, at(TUE, "22:00")))
    assert plan[f"chess@{TUE}"]["happened"] is False
    assert plan[f"yoga@{SUN}"]["start"] == f"{SUN} 13:00"
    assert plan["chess@2026-12-22"] == {"id": "chess@2026-12-22", "start": "2026-12-22 20:00", "end": "2026-12-22 21:00"}
    assert plan["yoga@2026-12-27"]["start"] == "2026-12-27 10:00"


def test_a_missed_fixed_event_stays_missed(des, fresh):
    live = edit(fresh, f"chess@{TUE}", happened=False)
    plan = by_id(solve(des, live, at(TUE, "22:00")))
    assert plan[f"chess@{TUE}"] == {"id": f"chess@{TUE}", "start": f"{TUE} 20:00", "end": f"{TUE} 21:00", "happened": False}


def test_pinned_future_entry_stays_put(des, fresh):
    live = edit(fresh, f"yoga@{SUN}", start=f"{SUN} 13:00", end=f"{SUN} 14:00", pinned=True)
    plan = by_id(solve(des, live, at(MON, "00:00")))
    assert plan[f"yoga@{SUN}"]["start"] == f"{SUN} 13:00"


def test_late_work_running_into_a_fixed_event_leaves_the_rest_of_it(des, fresh):
    plan = by_id(solve(des, edit(fresh, f"work@{TUE}", end=f"{TUE} 20:30"), at(TUE, "19:00")))
    assert (plan[f"chess@{TUE}"]["start"], plan[f"chess@{TUE}"]["end"]) == (f"{TUE} 20:00", f"{TUE} 21:00")
    assert plan[f"work@{TUE}"]["end"] == f"{TUE} 20:30"


def test_late_work_covering_a_fixed_event_drops_it(des, fresh):
    live = edit(fresh, f"work@{TUE}", end=f"{TUE} 21:00")
    plan = solve(des, live, at(TUE, "19:00"))
    assert by_id(plan)[f"chess@{TUE}"] == {"id": f"chess@{TUE}", "unplaced": True}
    later = by_id(solve(des, plan, at(TUE, "22:00")))  # the drop record survives later solves
    assert later[f"chess@{TUE}"] == {"id": f"chess@{TUE}", "unplaced": True}


def test_rolling_forward_keeps_the_log(des, fresh):
    live = solve(des, fresh, at(WED, "12:00"))
    later = by_id(solve(des, live, at("2026-12-31", "12:00")))  # far enough that Monday left the window
    assert later[f"work@{MON}"] == by_id(fresh)[f"work@{MON}"]


def test_live_file_round_trips(des, fresh, tmp_path):
    live = edit(fresh, f"judo@{MON}", happened=False)
    path = tmp_path / "live.toml"
    write(live, path, at(MON, "22:00"))
    assert tomllib.loads(path.read_text())["entry"] == sorted(live, key=lambda e: e["start"])


def test_reporting_late_work_after_judo_was_due(des, fresh):
    """Mon 17:00, work will run to 18:00. Judo was due at 16:45, so it's already a fact."""
    late = edit(fresh, f"work@{MON}", end=f"{MON} 18:00")
    solve(des, late, at(MON, "17:00"))  # judo left as "happened": contradictory, but no failure
    plan = by_id(solve(des, edit(late, f"judo@{MON}", happened=False), at(MON, "17:00")))
    assert clock(plan[f"judo@{MON}"]["start"]) >= at(MON, "18:15")  # after work, plus 15 min to get there
    assert_no_overlaps(plan.values())


# ---- On the way: judo is at 16:45 with 15 minutes of travel, so you leave at 16:30, when work ends

@pytest.mark.parametrize("hm, start", [("16:20", "16:45"), ("16:30", "16:45"), ("16:40", "16:45"), ("16:45", "16:45")])
def test_a_change_while_youre_on_the_way_leaves_that_event_where_it_is(des, fresh, hm, start):
    live = edit(fresh, f"yoga@{SUN}", pinned=True)  # nothing to do with judo
    assert by_id(solve(des, live, at(MON, hm)))[f"judo@{MON}"]["start"] == f"{MON} {start}"


def test_something_important_added_on_the_way_comes_after_it(des, fresh):
    des["event"].append({"name": "errand", "when": [f"{MON} 16:35"], "minutes": 30, "slide": "1d", "priority": 100})
    plan = by_id(solve(des, fresh, at(MON, "16:35")))
    assert plan[f"judo@{MON}"]["start"] == f"{MON} 16:45" and plan[f"errand@{MON}"]["start"] >= f"{MON} 18:45"


def test_youre_not_on_the_way_if_what_came_before_ran_late(des, fresh):
    plan = by_id(solve(des, edit(fresh, f"work@{MON}", end=f"{MON} 18:00"), at(MON, "16:35")))
    assert plan[f"judo@{MON}"]["start"] == f"{MON} 18:15"


def test_an_event_skipped_on_the_way_is_made_up_later(des, fresh):
    plan = by_id(solve(des, edit(fresh, f"judo@{MON}", happened=False), at(MON, "16:35")))
    assert plan[f"judo@{MON}"]["start"] >= f"{MON} 18:15"


def test_a_skipped_event_never_returns_to_its_slot(des, fresh):
    plan = by_id(solve(des, edit(fresh, f"judo@{MON}", happened=False), at(MON, "12:00")))  # skipped ahead of time
    judo = plan[f"judo@{MON}"]
    assert clock(judo["start"]) >= at(MON, "18:15")
    assert_no_overlaps(plan.values())


# ---- One-offs: `when` is a date

def once(name, when, **fields):
    return {"name": name, "when": [when], "minutes": 60, **fields}


def plan_with(des, live, now, *events):
    return by_id(solve({"event": des["event"] + list(events)}, live, now))


def test_a_one_off_at_a_set_time_stays_there_and_others_make_room(des, fresh):
    plan = plan_with(des, fresh, at(MON, "08:00"), once("dentist", f"{MON} 17:00", fixed=True))
    assert plan[f"dentist@{MON}"]["start"] == f"{MON} 17:00"
    assert plan[f"judo@{MON}"]["start"] != f"{MON} 16:45"
    assert_no_overlaps(plan.values())
    assert "dentist@2026-12-21" not in plan  # once


@pytest.mark.parametrize("now", ["08:00", "13:59", "14:30"])  # work is under way, and then the dentist is too
def test_a_one_off_during_work_keeps_the_rest_of_work(des, fresh, now):
    des = {"event": des["event"] + [once("dentist", f"{MON} 14:00", fixed=True)]}
    plan = by_id(solve(des, list(fresh), at(MON, "08:00")))
    plan = by_id(solve(des, list(plan.values()), at(MON, now)))
    assert plan[f"dentist@{MON}"]["start"] == f"{MON} 14:00"
    assert plan[f"work@{MON}"]["end"] == f"{MON} 16:30"
    assert plan[f"judo@{MON}"]["start"] == f"{MON} 16:45"


def test_a_one_off_running_into_the_start_of_work_keeps_work(des, fresh):
    des = {"event": des["event"] + [once("dentist", f"{TUE} 07:00", fixed=True)]}
    live = list(by_id(solve(des, fresh, at(MON, "20:00"))).values())
    plan = by_id(solve(des, edit(live, f"dentist@{TUE}", end=f"{TUE} 08:30"), at(TUE, "07:30")))
    assert plan[f"work@{TUE}"]["start"] == f"{TUE} 08:00"


def test_a_one_off_that_covers_a_fixed_event_replaces_it(des, fresh):
    plan = plan_with(des, fresh, at(MON, "08:00"), once("concert", f"{TUE} 19:00", minutes=180, fixed=True))
    assert plan[f"chess@{TUE}"].get("unplaced")
    assert plan[f"sleep@{TUE}"]["start"] == f"{TUE} 22:00"


def test_as_near_as_possible_goes_by_priority(des, fresh):
    low, high = (plan_with(des, fresh, at(MON, "08:00"), once("errand", f"{MON} 08:00", slide="7d", priority=p)) for p in (5, 100))
    assert high[f"errand@{MON}"]["start"] == f"{MON} 16:30"  # straight after work: judo makes room
    assert high[f"judo@{MON}"]["start"] != f"{MON} 16:45"
    assert low[f"judo@{MON}"]["start"] == f"{MON} 16:45"      # low priority waits for a gap
    assert low[f"errand@{MON}"]["start"] > f"{MON} 18:45"
    assert_no_overlaps(low.values())
    assert_no_overlaps(high.values())


def test_a_bedtime_moved_past_midnight_leaves_no_old_bedtime_behind(des, fresh):
    sleep = next(e for e in des["event"] if e["name"] == "sleep")
    sleep["when"], sleep["minutes"] = ["daily 01:00"], "6h"
    out = solve(des, fresh, at(MON, "12:00"), log=lambda s: None)
    nights = [e["start"] for e in out if e["id"].startswith("sleep@") and e.get("start", "") > "2026-12-14 12:00"]
    assert nights[0] == "2026-12-15 01:00"
    assert all(s.endswith("01:00") for s in nights)
    assert_no_overlaps([e for e in out if e.get("start", "") > "2026-12-14 12:00"])


@pytest.mark.parametrize("text, total", [("1h30m", 90), ("1h30", 90), ("45", 45), ("45m", 45), (45, 45), ("6d", 8640)])
def test_lengths_written_by_hand(text, total):
    assert minutes(text) == total
