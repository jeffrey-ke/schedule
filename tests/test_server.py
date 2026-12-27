"""The web API: each edit is applied to live.toml, checked against the you-own-the-past rules, and re-solved."""
import pathlib, tomllib
from datetime import datetime
import pytest
from fastapi.testclient import TestClient
import server
from conftest import python, set_clock
from solve import clock

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "option-a.toml"
MON = "2026-12-14"


@pytest.fixture
def api(tmp_path):
    (tmp_path / "desiderata.toml").write_text(FIXTURE.read_text())  # a copy: some tests change it
    server.S.update(desiderata=tmp_path / "desiderata.toml", live=tmp_path / "live.toml", report=[])
    set_clock(f"{MON} 00:00")
    client = TestClient(server.app)
    client.post("/api/reset")
    server.undo_stack.clear()
    server.redo_stack.clear()
    return client


def entry(state, id):
    return next(e for e in state["entries"] if e["id"] == id)


def post(api, path, body, status=200):
    r = api.post(path, json=body)
    assert r.status_code == status, r.text
    return r.json()


def at(api, now):
    """Later that day: the page asks for the state again."""
    set_clock(now)
    return api.get("/api/state").json()


def test_state_marks_started_and_changed_entries(api):
    s = at(api, f"{MON} 16:00")
    work = entry(s, f"work@{MON}")
    assert work["started"] and not work["changed"] and work["before"] == 30
    assert not entry(s, f"judo@{MON}")["started"]


def test_late_work_moves_the_judo_and_reports_it(api):
    at(api, f"{MON} 16:00")
    s = post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 18:00"})
    judo = entry(s, f"judo@{MON}")
    assert judo["start"] == f"{MON} 18:15" and judo["changed"]
    assert any(line.startswith(f"judo@{MON}") for line in s["report"])
    assert 'end = "2026-12-14 18:00"' in server.S["live"].read_text()  # the edit is in live.toml


def test_you_own_the_past_and_the_solver_owns_the_future(api):
    at(api, f"{MON} 16:00")
    post(api, "/api/edit", {"id": f"judo@{MON}", "end": f"{MON} 19:00"}, 400)      # not started: can't set its end
    post(api, "/api/edit", {"id": f"judo@{MON}", "start": f"{MON} 15:00", "end": f"{MON} 16:30"}, 400)   # into the past
    post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 07:00"}, 400)     # ends before it starts
    post(api, "/api/edit", {"id": "nothing@2026-12-14", "end": f"{MON} 18:00"}, 404)


def test_a_started_event_can_have_begun_at_another_time(api):
    at(api, f"{MON} 16:00")
    s = post(api, "/api/edit", {"id": f"work@{MON}", "start": f"{MON} 09:00"})
    work = entry(s, f"work@{MON}")
    assert (work["start"], work["end"], work["pinned"]) == (f"{MON} 09:00", f"{MON} 16:30", False)
    post(api, "/api/edit", {"id": f"work@{MON}", "start": f"{MON} 16:30"}, 400)  # not after its end
    s = post(api, "/api/edit", {"id": f"work@{MON}", "start": f"{MON} 09:00", "end": f"{MON} 17:30"})  # all of it shifted
    work = entry(s, f"work@{MON}")
    assert (work["start"], work["end"]) == (f"{MON} 09:00", f"{MON} 17:30")
    assert entry(s, f"judo@{MON}")["start"] == f"{MON} 17:45"


def test_still_up_past_bedtime(api):
    at(api, "2026-12-15 00:30")  # the plan thinks sleep began at 22:00
    s = post(api, "/api/edit", {"id": f"sleep@{MON}", "start": "2026-12-15 01:00"})
    sleep = entry(s, f"sleep@{MON}")
    assert (sleep["start"], sleep["end"]) == ("2026-12-15 01:00", "2026-12-15 07:00")
    assert sleep["pinned"] and not sleep["started"]
    s = at(api, "2026-12-15 12:00")  # and it stays that way
    s = post(api, "/api/edit", {"id": "work@2026-12-15", "end": "2026-12-15 17:00"})
    assert entry(s, f"sleep@{MON}")["start"] == "2026-12-15 01:00"


def test_a_moved_event_isnt_pinned_until_you_pin_it(api):
    id, move = "yoga@2026-12-20", {"start": "2026-12-20 16:00", "end": "2026-12-20 17:00"}
    yoga = entry(post(api, "/api/edit", {"id": id, **move}), id)
    assert (yoga["start"], yoga["ideal"], yoga["pinned"]) == (move["start"], move["start"], False)
    concert = {"name": "concert", "when": ["2026-12-20 16:00"], "minutes": 120, "min_minutes": 120, "slide": 0, "priority": None, "fixed": True,
             "before": 0, "after": 0, "gap": 0}
    yoga = entry(post(api, "/api/desiderata", {"name": None, "event": concert}), id)
    assert yoga["start"] != move["start"] and yoga["ideal"] == move["start"]  # it gives way, and still aims for it
    post(api, "/api/undo", {})
    assert entry(post(api, "/api/edit", {"id": id, "pinned": True}), id)["pinned"]
    yoga = entry(post(api, "/api/desiderata", {"name": None, "event": concert}), id)
    assert (yoga["start"], yoga["pinned"]) == (move["start"], True)  # the overlap is up to you
    yoga = entry(post(api, "/api/edit", {"id": id, "pinned": False}), id)
    assert not yoga["pinned"] and yoga["start"] != move["start"]


def test_one_night_can_be_unpinned_and_pinned_again(api):
    id, next_ = f"sleep@{MON}", "sleep@2026-12-15"
    assert entry(api.get("/api/state").json(), id)["fixed"]
    s = post(api, "/api/edit", {"id": id, "pinned": False})
    assert (entry(s, id)["fixed"], entry(s, id)["pinned"], entry(s, id)["start"]) == (False, False, f"{MON} 22:00")
    assert entry(s, next_)["fixed"]
    s = post(api, "/api/edit", {"id": id, "pinned": True})
    assert entry(s, id)["fixed"] and entry(s, id)["pinned"]


def test_an_event_that_never_moves_stays_exactly_where_you_drag_it(api):
    post(api, "/api/edit", {"id": "work@2026-12-15", "start": "2026-12-15 11:00", "end": "2026-12-15 19:30"})
    s = post(api, "/api/edit", {"id": "chess@2026-12-15", "start": "2026-12-15 18:00", "end": "2026-12-15 19:00"})
    assert [entry(s, f"{n}@2026-12-15")["start"][-5:] for n in ("work", "chess")] == ["11:00", "18:00"]


def test_didnt_happen_and_undo(api):
    at(api, "2026-12-15 22:00")
    s = post(api, "/api/edit", {"id": "chess@2026-12-15", "happened": False})
    assert entry(s, "chess@2026-12-15")["happened"] is False
    s = post(api, "/api/edit", {"id": "chess@2026-12-15", "happened": True})
    assert entry(s, "chess@2026-12-15")["happened"] is True


def test_start_over_keeps_a_backup(api):
    at(api, f"{MON} 16:00")
    post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 18:00"})
    s = post(api, "/api/reset", {})
    assert entry(s, f"work@{MON}")["end"] == f"{MON} 16:30"
    assert 'end = "2026-12-14 18:00"' in server.S["live"].with_suffix(".bak.toml").read_text()


def read_entries():
    return {e["id"]: str(e) for e in tomllib.loads(server.S["live"].read_text())["entry"]}


def test_time_passing_only_moves_the_line(api):
    before = read_entries()
    s = at(api, f"{MON} 17:00")
    assert s["now"] == f"{MON} 17:00" and entry(s, f"work@{MON}")["started"]
    assert before.items() <= read_entries().items()  # no re-plan: at most, a day that came within reach was added
    s = post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 18:00"})  # the next edit re-plans from 17:00
    assert entry(s, f"judo@{MON}")["start"] == f"{MON} 16:45"  # judo began before 17:00: it's in the past now


def test_the_time_is_the_computers_and_nothing_in_the_app_changes_it(api, monkeypatch):
    monkeypatch.setattr(server, "current_now", python["now"])
    before, s, after = datetime.now(), api.get("/api/state").json(), datetime.now()
    assert f"{before:%Y-%m-%d %H:%M}" <= s["now"] <= f"{after:%Y-%m-%d %H:%M}"
    assert api.post("/api/now", json={"now": f"{MON} 16:00"}).status_code in (404, 405)


def test_doing_it_later_means_later_than_the_time_it_is(api):
    """Even if the plan is hours behind: three things were due around noon, and none of them happened."""
    for name, when, priority in [("painting", "12:00", 50), ("laundry", "13:00", 40), ("letters", "14:00", 30)]:
        add(api, {**NEAR, "name": name, "when": [f"2026-12-19 {when}"], "minutes": 60, "min_minutes": 60, "priority": priority})
    at(api, "2026-12-19 14:35")
    for name in ("painting", "laundry", "letters"):
        s = post(api, "/api/edit", {"id": f"{name}@2026-12-19", "happened": False})
    assert all(entry(s, f"{name}@2026-12-19")["start"] >= "2026-12-19 14:35" for name in ("painting", "laundry", "letters"))


def test_skipping_a_coming_up_event_replans_it_elsewhere(api):
    at(api, f"{MON} 16:00")
    s = post(api, "/api/edit", {"id": f"judo@{MON}", "happened": False})
    judo = entry(s, f"judo@{MON}")
    assert judo["happened"] and clock(judo["start"]) >= clock(f"{MON} 18:15")  # placed again, after its old slot


def test_an_event_has_begun_once_you_leave_for_it(api):
    """judo is at 16:45, with 15 minutes of travel."""
    judo, started = f"judo@{MON}", lambda hm: entry(at(api, f"{MON} {hm}"), f"judo@{MON}")["started"]
    assert [started(hm) for hm in ("16:29", "16:30", "16:45")] == [False, True, True]
    at(api, f"{MON} 16:40")
    s = post(api, "/api/edit", {"id": "yoga@2026-12-20", "pinned": True})
    assert entry(s, judo)["start"] == f"{MON} 16:45"
    s = post(api, "/api/edit", {"id": judo, "end": f"{MON} 18:45"})  # it can already be made longer
    assert (entry(s, judo)["start"], entry(s, judo)["end"]) == (f"{MON} 16:45", f"{MON} 18:45")
    s = post(api, "/api/edit", {"id": judo, "start": f"{MON} 17:00", "end": f"{MON} 18:30"})  # or later: you haven't left
    assert entry(s, judo)["start"] == f"{MON} 17:00" and not entry(s, judo)["started"] and s["undo"] == "move judo"
    post(api, "/api/undo", {})
    s = post(api, "/api/edit", {"id": judo, "happened": False})
    assert entry(s, judo)["start"] >= f"{MON} 18:45" and s["undo"] == "do judo later"


def test_work_running_late_means_you_havent_left(api):
    at(api, f"{MON} 16:40")
    s = post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 18:00"})
    assert entry(s, f"judo@{MON}")["start"] == f"{MON} 18:15" and not entry(s, f"judo@{MON}")["started"]


def test_an_event_that_started_can_run_late(api):
    s = at(api, f"{MON} 16:45")
    assert entry(s, f"judo@{MON}")["started"]
    s = post(api, "/api/edit", {"id": f"judo@{MON}", "end": f"{MON} 18:45"})  # so it can run late
    assert entry(s, f"judo@{MON}")["end"] == f"{MON} 18:45"


def test_undo_and_redo_restore_the_whole_plan(api):
    at(api, f"{MON} 08:00")
    before = server.S["live"].read_text()
    s = post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 18:00"})
    after = server.S["live"].read_text()
    assert s["undo"] == "work +90 min" and s["redo"] is None
    s = post(api, "/api/undo", {})
    assert server.S["live"].read_text() == before and s["redo"] == "work +90 min"
    post(api, "/api/redo", {})
    assert server.S["live"].read_text() == after


def test_undo_covers_start_over_and_leaves_the_time_alone(api):
    at(api, f"{MON} 08:00")
    post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 18:00"})
    at(api, f"{MON} 18:15")
    post(api, "/api/reset", {})
    s = post(api, "/api/undo", {})
    assert entry(s, f"work@{MON}")["end"] == f"{MON} 18:00" and s["now"] == f"{MON} 18:15"
    s = post(api, "/api/undo", {})
    assert entry(s, f"work@{MON}")["end"] == f"{MON} 16:30" and s["now"] == f"{MON} 18:15"


def test_undo_with_nothing_to_undo_and_a_new_edit_clears_redo(api):
    post(api, "/api/undo", {}, 400)
    pin = {"id": f"judo@{MON}", "pinned": True}
    post(api, "/api/edit", pin)
    post(api, "/api/undo", {})
    post(api, "/api/edit", {"id": "yoga@2026-12-20", "pinned": True})
    post(api, "/api/redo", {}, 400)
    post(api, "/api/edit", {"id": "yoga@2026-12-20", "pinned": True})  # no change: not recorded
    at(api, f"{MON} 16:45")  # nor is time passing
    assert len(server.undo_stack) == 1


def test_a_rejected_edit_is_not_recorded(api):
    post(api, "/api/edit", {"id": f"judo@{MON}", "end": f"{MON} 19:00"}, 400)
    assert server.undo_stack == []


def test_start_over_midday_keeps_todays_earlier_events(api):
    at(api, f"{MON} 16:45")
    s = post(api, "/api/reset", {})
    assert entry(s, f"work@{MON}")["start"] == f"{MON} 08:00" and s["now"] == f"{MON} 16:45"
    assert entry(s, f"judo@{MON}")["start"] == f"{MON} 16:45"


# ---- Editing the desiderata

@pytest.fixture
def want(api, tmp_path):
    """want(name, **changes) edits one event of a private copy of the desiderata."""
    path = tmp_path / "desiderata.toml"
    path.write_text(FIXTURE.read_text().replace("priority = 60", "priority = 60  # keep me"))
    server.S["desiderata"] = path

    def change(which, status=200, /, **changes):
        old = next(w for w in api.get("/api/state").json()["desiderata"] if w["name"] == which)
        return post(api, "/api/desiderata", {"name": which, "event": {**old, **changes}}, status)
    change.path = path
    return change


NEW = {"name": "piano", "when": ["Thu 17:00"], "minutes": 45, "min_minutes": 30, "slide": 60, "priority": 40,
       "fixed": False, "before": 0, "after": 0, "gap": 0}


def test_changing_an_event_edits_only_its_lines_and_replans(want):
    old = want.path.read_text()
    s = want("judo", when=["Mon 17:00", "Tue 16:45", "Fri 16:45"])
    assert entry(s, f"judo@{MON}")["start"] == f"{MON} 17:00"
    assert want.path.read_text() == old.replace('"Mon 16:45", "Tue 16:45", "Fri', '"Mon 17:00", "Tue 16:45", "Fri')
    s = want("judo", min_minutes=45, slide=1500)
    assert s["undo"] == "judo: shortest 1h → 45m, can move 6d → 1d1h"
    assert "# keep me" in want.path.read_text()


def test_saving_an_unchanged_event_does_nothing(want):
    old = want.path.read_text()
    for name in ["sleep", "work", "judo", "yoga", "supper"]:
        assert want(name)["undo"] is None
    assert want.path.read_text() == old


def test_add_and_delete_an_event(api, want):
    old = want.path.read_text()
    s = post(api, "/api/desiderata", {"name": None, "event": NEW})
    assert entry(s, "piano@2026-12-17")["start"] == "2026-12-17 17:00"
    assert want.path.read_text().startswith(old.rstrip("\n") + "\n\n[[event]]\n")
    s = post(api, "/api/desiderata", {"name": "piano", "event": None})
    assert not any(e["name"] == "piano" for e in s["entries"])
    assert want.path.read_text().rstrip() == old.rstrip()


def test_undo_restores_the_desiderata_and_the_plan(api, want):
    old, plan = want.path.read_text(), server.S["live"].read_text()
    want("work", minutes=600, min_minutes=600)
    new = want.path.read_text()
    s = post(api, "/api/undo", {})
    assert want.path.read_text() == old and server.S["live"].read_text() == plan
    assert next(w for w in s["desiderata"] if w["name"] == "work")["minutes"] == 510
    post(api, "/api/redo", {})
    assert want.path.read_text() == new


def test_undo_never_overwrites_a_hand_edit(api, want):
    post(api, "/api/edit", {"id": "yoga@2026-12-20", "start": "2026-12-20 13:00", "end": "2026-12-20 14:00"})
    want.path.write_text(want.path.read_text() + "\n# by hand\n")
    post(api, "/api/undo", {})  # a schedule edit: doesn't touch the file
    want("judo", priority=61)
    want.path.write_text(want.path.read_text() + "\n# by hand again\n")
    post(api, "/api/undo", {}, 409)
    assert want.path.read_text().endswith("# by hand\n\n# by hand again\n") and "priority = 61" in want.path.read_text()


def test_fixed_events_carry_no_priority(want):
    s = want("judo", fixed=True, priority=None)
    judo = next(w for w in s["desiderata"] if w["name"] == "judo")
    assert judo["fixed"] and judo["priority"] is None and judo["slide"] == 0 and judo["gap"] == 0
    s = want("judo", fixed=False, priority=50, slide=60)
    assert "fixed" not in want.path.read_text().split('name = "judo"')[1].split("[[event]]")[0]


def test_renaming_keeps_the_log_and_the_pins(api, want):
    at(api, f"{MON} 09:00")
    post(api, "/api/edit", {"id": f"work@{MON}", "end": f"{MON} 17:30"})
    s = want("work", name="job")
    assert entry(s, f"job@{MON}")["end"] == f"{MON} 17:30"
    assert not any(e["name"] == "work" for e in s["entries"])


def test_bad_desiderata_are_refused_and_nothing_is_written(api, want):
    old = want.path.read_text()
    want("judo", 400, name="work")                                # taken
    want("judo", 400, min_minutes=120)                            # shortest over length
    want("judo", 400, when=["Mon 16:45", "weekdays 09:00"])       # twice on Monday
    want("judo", 400, when=["Someday 16:45"])
    want("judo", 400, priority=None)
    want("judo", 400, name="a@b")
    want("judo", 400, when=[])
    post(api, "/api/desiderata", {"name": "nothing", "event": NEW}, 404)
    assert want.path.read_text() == old and server.undo_stack == []


def test_pages_load(api):
    for path in ["/", "/desiderata", "/static/common.js", "/static/common.css"]:
        assert api.get(path).status_code == 200


# ---- One-offs

ONCE = {**NEW, "name": "dentist", "when": ["2026-12-15 14:00"], "minutes": 60, "min_minutes": 60, "slide": 0,
        "priority": None, "fixed": True}
NEAR = {**ONCE, "name": "errand", "when": [f"{MON} 09:00"], "slide": 7 * 1440, "priority": 50, "fixed": False}


def add(api, event, status=200):
    return post(api, "/api/desiderata", {"name": None, "event": event}, status)


def test_add_move_and_cancel_a_one_off(api, want):
    old = want.path.read_text()
    s = add(api, ONCE)
    assert entry(s, "dentist@2026-12-15")["start"] == "2026-12-15 14:00" and s["undo"] == "add dentist"
    assert entry(s, "work@2026-12-15")["end"] == "2026-12-15 16:30"
    s = want("dentist", when=["2026-12-16 10:00"])
    assert [e["start"] for e in s["entries"] if e["name"] == "dentist"] == ["2026-12-16 10:00"]
    s = post(api, "/api/desiderata", {"name": "dentist", "event": None})
    assert not any(e["name"] == "dentist" for e in s["entries"])
    for _ in range(3):
        post(api, "/api/undo", {})
    assert want.path.read_text() == old


def test_start_over_keeps_one_offs(api, want):
    add(api, ONCE)
    s = post(api, "/api/reset", {})
    assert entry(s, "dentist@2026-12-15")["start"] == "2026-12-15 14:00"


def test_as_near_as_possible_to_a_past_time_means_from_now(api, want):
    at(api, f"{MON} 16:45")
    s = add(api, NEAR)
    assert next(w for w in s["desiderata"] if w["name"] == "errand")["when"] == [f"{MON} 16:45"]
    assert entry(s, f"errand@{MON}")["start"] > f"{MON} 16:45"
    add(api, {**ONCE, "when": [f"{MON} 09:00"]}, 400)  # a set time can't be in the past


def test_a_one_off_beyond_the_horizon_is_shown_but_not_planned(api, want):
    s = add(api, {**ONCE, "when": ["2027-03-01 14:00"]})
    e = entry(s, "dentist@2027-03-01")
    assert e["unplanned"] and e["end"] == "2027-03-01 15:00"
    assert "dentist" not in server.S["live"].read_text()


def test_a_one_off_thats_over_leaves_the_list_and_frees_its_name(api, want):
    add(api, ONCE)
    add(api, {**ONCE, "when": ["2026-12-17 14:00"]}, 400)  # still coming up
    s = at(api, "2026-12-15 16:45")
    assert not any(w["name"] == "dentist" for w in s["desiderata"])
    add(api, {**ONCE, "when": ["2026-12-15 20:00"]}, 400)  # same day: it would be the same entry
    s = add(api, {**ONCE, "when": ["2026-12-17 14:00"]})
    assert [e["id"] for e in s["entries"] if e["name"] == "dentist"] == ["dentist@2026-12-15", "dentist@2026-12-17"]
    assert want.path.read_text().count('"dentist"') == 1


def test_bad_one_offs_are_refused(api, want):
    old = want.path.read_text()
    add(api, {**ONCE, "when": ["2026-02-31 14:00"]}, 400)
    add(api, {**ONCE, "when": ["2026-12-15 14:00", "Mon 14:00"]}, 400)
    add(api, {**ONCE, "name": "judo"}, 400)
    assert want.path.read_text() == old
