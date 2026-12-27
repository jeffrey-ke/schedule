"""What the API promises whatever you do: every operation is all or nothing, can be undone, and leaves the past alone."""
import random
import tomllib

import pytest
from fastapi.testclient import TestClient

import server
from solve import DAYS, clock, fmt

MON, TUE, WED = "2026-12-14", "2026-12-15", "2026-12-16"
DAY = 1440

WEEK = """
[[event]]
name = "sleep"
when = ["daily 22:00"]
minutes = "9h"
fixed = true

[[event]]
name = "work"
when = ["weekdays 08:00"]
minutes = "8h30m"
before = "30m"
fixed = true

[[event]]
name = "chess"
when = ["Tue 20:00"]
minutes = "1h"
fixed = true

[[event]]
name = "judo"
when = ["Mon 16:45", "Wed 16:45", "Fri 16:45"]
minutes = "1h30m"
min_minutes = "1h"
slide = "3d"
before = "15m"
after = "30m"
gap = "20h"
priority = 60

[[event]]
name = "call"
when = ["Tue 18:00"]
minutes = "1h"
slide = "1h"
priority = 80

[[event]]
name = "tidying"
when = ["Sat 09:00"]
minutes = "3h"
slide = "1d"
priority = 20
"""

PIANO = {"name": "piano", "when": ["Thu 17:00"], "minutes": 45, "min_minutes": 30, "slide": 60, "priority": 40,
         "fixed": False, "before": 0, "after": 0, "gap": 0}
EXACT = {**PIANO, "name": "dentist", "when": [f"{TUE} 14:00"], "minutes": 60, "min_minutes": 60, "slide": 0,
         "priority": None, "fixed": True}
NEAR = {**EXACT, "name": "errand", "when": [f"{MON} 17:00"], "slide": 7 * DAY, "priority": 50, "fixed": False}


class App:
    """The server on private files, driven only through its API."""

    def __init__(self, folder):
        self.http = TestClient(server.app, raise_server_exceptions=False)
        self.desiderata, self.live = folder / "desiderata.toml", folder / "live.toml"

    def post(self, path, **body):
        return self.http.post(f"/api/{path}", json=body)

    def do(self, path, **body):
        r = self.post(path, **body)
        assert r.status_code == 200, r.text
        return r.json()

    def state(self):
        r = self.http.get("/api/state")
        assert r.status_code == 200, r.text
        return r.json()

    def want(self, name, /, **changes):
        old = next(w for w in self.state()["desiderata"] if w["name"] == name)
        return self.post("desiderata", name=name, event={**old, **changes})

    def add(self, event, **changes):
        return self.post("desiderata", name=None, event={**event, **changes})

    def everything(self):
        """Both files and what the page is shown, except the names on the undo and redo buttons."""
        state = self.state()  # first: reading may extend the plan
        return self.files(), {k: v for k, v in state.items() if k not in ("undo", "redo")}

    def files(self):
        return self.desiderata.read_bytes(), self.live.read_bytes()


def start(monkeypatch, folder, text=WEEK, now=f"{MON} 00:00"):
    app = App(folder)
    app.desiderata.write_text(text)
    for key, value in {"desiderata": app.desiderata, "live": app.live, "simulated": clock(now), "report": []}.items():
        monkeypatch.setitem(server.S, key, value)
    app.http.post("/api/reset")
    server.undo_stack.clear()
    server.redo_stack.clear()
    return app


@pytest.fixture
def app(monkeypatch, tmp_path):
    return start(monkeypatch, tmp_path)


def entry(state, id):
    return next(e for e in state["entries"] if e["id"] == id)


def span(e):
    return clock(e["start"]), clock(e["end"])


def overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]


def past(state, now):
    """What happened up to now, by id."""
    return {e["id"]: (e["start"], e["end"]) for e in state["entries"] if "start" in e and e["happened"] and clock(e["start"]) <= now}


def assert_refused(app, send, readable=True):
    """send() is refused, says why, and changes nothing at all."""
    before = app.state(), app.files()
    r = send()
    assert 400 <= r.status_code < 500, f"{r.status_code}: {r.text}"
    if readable:
        assert_readable(r.json()["detail"])
    assert (app.state(), app.files()) == before


def assert_readable(detail):
    assert isinstance(detail, str), detail
    assert " " in detail and detail.rstrip().endswith((".", "?", "!")), detail
    for jargon in ["INFEASIBLE", "Unprocessable", "pydantic", "regex", "pattern", "isoformat", "Traceback"]:
        assert jargon not in detail


# ---- Any sequence of operations

def random_operation(rnd, state):
    """Something the page could send now: (path, body, the names it's about)."""
    now = clock(state["now"])
    shown = [e for e in state["entries"] if "start" in e]
    e = rnd.choice([e for e in shown if abs(clock(e["start"]) - now) < 3 * DAY or e.get("unplanned")])
    w = rnd.choice(state["desiderata"])
    s, t = span(e)
    by = rnd.choice([-120, -30, 30, 240, DAY])
    at = fmt(now + rnd.randrange(-120, rnd.choice([4, 4, 40]) * DAY, 5))
    new = f"new{rnd.randrange(1000)}"
    kind = rnd.choice(["end", "end", "move", "move", "miss", "cancel", "unpin", "unpin", "pin", "now", "now", "want", "rename", "delete", "weekly",
                       "exact", "near", "near", "after", "after", "reset"])
    if kind == "end":
        return "edit", {"id": e["id"], "end": fmt(t + rnd.choice([-15, 15, 30, 60]))}, {e["name"]}
    if kind == "move":
        return "edit", {"id": e["id"], "start": fmt(s + by), "end": fmt(t + by)}, {e["name"]}
    if kind == "miss":
        return "edit", {"id": e["id"], "happened": not e["happened"]}, {e["name"]}
    if kind == "cancel":
        return "edit", {"id": e["id"], "cancelled": True}, {e["name"]}
    if kind in ("pin", "unpin"):
        return "edit", {"id": e["id"], "pinned": kind == "pin"}, {e["name"]}
    if kind == "now":
        return "now", {"now": fmt(now + rnd.choice([60, 300, DAY]))}, set()
    if kind == "want":
        change = rnd.choice([*[{"fixed": False, "priority": 50, "slide": 7 * DAY, "follows": e["id"]}] * 3 * w["once"], {"before": 30}, {"after": 45}, {"minutes": w["minutes"] + 30}, {"minutes": 5},
                             {"fixed": True, "priority": None}, {"fixed": False, "priority": rnd.randint(1, 100), "slide": 120}])
        return "desiderata", {"name": w["name"], "event": {**w, **change}}, {w["name"]}
    if kind == "rename":
        name = rnd.choice([new, "work"])
        return "desiderata", {"name": w["name"], "event": {**w, "name": name}}, {w["name"], name}
    if kind == "delete":
        return "desiderata", {"name": w["name"], "event": None}, {w["name"]}
    if kind == "reset":
        return "reset", {}, {x["name"] for x in state["entries"]}
    if kind == "after":
        return "desiderata", {"name": None, "event": {**NEAR, "name": new, "priority": rnd.randint(1, 100), "follows": e["id"]}}, {new}
    base, when = {"weekly": (PIANO, [f"{day} {rnd.randrange(10, 22)}:15" for day in rnd.sample(DAYS, 2)]), "exact": (EXACT, [at]), "near": (NEAR, [at])}[kind]
    return "desiderata", {"name": None, "event": {**base, "name": new, "when": when}}, {new}


@pytest.mark.parametrize("seed", range(20))
def test_any_sequence_of_operations_is_all_or_nothing_and_can_be_undone(app, seed):
    rnd = random.Random(seed)
    history = [app.everything()]
    for _ in range(12):
        before, state = app.everything(), app.state()
        path, body, about = random_operation(rnd, state)
        r = app.post(path, **body)
        assert r.status_code < 500, (path, body)
        after = app.everything()
        for text in after[0]:
            tomllib.loads(text.decode())
        if r.status_code != 200:
            assert isinstance(r.json()["detail"], str)
            assert (after, app.state()) == (before, state), (path, body)
            continue
        then = min(clock(state["now"]), clock(after[1]["now"]))
        was, now_is = past(before[1], then), past(after[1], clock(after[1]["now"]))
        kept = {id: x for id, x in was.items() if id.split("@")[0] not in about}
        assert kept == {id: now_is.get(id) for id in kept}, (path, body)
        if after[0] == before[0] and after[1]["now"] == before[1]["now"]:
            history[-1] = after
            continue
        history.append(after)
        if rnd.random() < 0.25:  # change your mind, then carry on
            app.do("undo")
            history.pop()
            assert app.everything() == history[-1]
    app.do("now", now=fmt(clock(app.state()["now"]) + 5))  # so there's nothing left to redo
    history.append(app.everything())
    for step, moments in [("undo", history[::-1]), ("redo", history)]:
        seen = [app.everything()]
        for _ in range(50):  # more than there can be
            r = app.post(step)
            if r.status_code != 200:
                break
            now = app.everything()
            if where(now) != where(seen[-1]):
                seen.append(now)
        assert r.status_code == 400
        assert [where(m) for m in seen] == [where(m) for m in moments]


def where(moment):
    files, state = moment
    return files, state["now"]


# ---- Undo and redo, for each kind of operation

JUDO = f"judo@{MON}"
OPERATIONS = {  # each done at Monday 17:00, when work is over and judo has begun
    "it ran long": lambda app: app.post("edit", id=JUDO, end=f"{MON} 19:00"),
    "it began at another time": lambda app: app.post("edit", id=JUDO, start=f"{MON} 16:55", end=f"{MON} 18:25"),
    "it starts later": lambda app: app.post("edit", id=JUDO, start=f"{MON} 17:30", end=f"{MON} 19:00"),
    "it didn't happen": lambda app: app.post("edit", id=JUDO, happened=False),
    "it happened after all": lambda app: app.post("edit", id="work@2026-12-14", happened=True),
    "cancel": lambda app: app.post("edit", id=f"judo@{WED}", cancelled=True),
    "do it later": lambda app: app.post("edit", id=f"judo@{WED}", happened=False),
    "move": lambda app: app.post("edit", id=f"call@{TUE}", start=f"{TUE} 18:30", end=f"{TUE} 19:30"),
    "pin": lambda app: app.post("edit", id=f"call@{TUE}", pinned=True),
    "unpin": lambda app: app.post("edit", id=f"judo@{WED}", pinned=False),
    "unpin one that never moves": lambda app: app.post("edit", id=f"work@{TUE}", pinned=False),
    "change an event": lambda app: app.want("judo", when=["Mon 17:30", "Wed 18:00"], minutes=60),
    "rename": lambda app: app.want("judo", name="climbing"),
    "add": lambda app: app.add(PIANO),
    "add an exact one-off": lambda app: app.add(EXACT),
    "add a one-off as near as possible": lambda app: app.add(NEAR, when=[f"{TUE} 09:00"]),
    "delete": lambda app: app.post("desiderata", name="call", event=None),
    "next event": lambda app: app.post("now", now=f"{MON} 22:00"),
    "start over": lambda app: app.post("reset"),
}


@pytest.fixture
def monday(app):
    """A plan that has already been changed by hand, so that each operation below has something to change."""
    app.do("now", now=f"{MON} 17:00")
    app.do("edit", id="work@2026-12-14", happened=False)
    app.do("edit", id=f"judo@{WED}", start=f"{WED} 18:00", end=f"{WED} 19:30")
    app.do("edit", id=f"judo@{WED}", pinned=True)
    return app


@pytest.mark.parametrize("kind", OPERATIONS)
def test_undo_and_redo_bring_back_everything_the_page_shows(monday, kind):
    earlier = monday.state()["undo"]
    before = monday.everything()
    r = OPERATIONS[kind](monday)
    assert r.status_code == 200, r.text
    label = r.json()["undo"]
    after = monday.everything()
    assert where(after) != where(before)
    assert label and label != earlier and r.json()["redo"] is None

    undone = monday.do("undo")
    assert (undone["undo"], undone["redo"]) == (earlier, label)
    assert monday.everything() == before  # the report too

    redone = monday.do("redo")
    assert (redone["undo"], redone["redo"]) == (label, None)
    assert monday.everything() == after


def test_undo_goes_back_to_the_simulated_time_from_the_real_clock(app):
    before = app.everything()
    s = app.do("now", now=None)
    assert s["simulated"] is False
    app.do("undo")
    assert app.everything() == before


@pytest.mark.parametrize("kind", ["change an event", "rename", "add", "add an exact one-off", "delete"])
@pytest.mark.parametrize("step", ["undo", "redo"])
def test_undo_and_redo_never_overwrite_a_hand_edit(monday, kind, step):
    before = monday.everything()
    OPERATIONS[kind](monday)
    after = monday.everything()
    if step == "redo":
        monday.do("undo")
    saved = monday.desiderata.read_text()
    monday.desiderata.write_text(saved + "\n# by hand\n")
    assert_refused(monday, lambda: monday.post(step))
    assert monday.post(step).status_code == 409
    monday.desiderata.write_text(saved)  # the history is still there
    monday.do(step)
    assert monday.everything() == (before if step == "undo" else after)


# ---- What the pages read

def test_the_state_has_what_both_pages_need(app):
    s = app.do("now", now=f"{MON} 16:45")  # as when judo is made current
    assert (s["now"], s["simulated"], s["undo"], s["redo"]) == (f"{MON} 16:45", True, "change current event", None)
    for e in s["entries"]:
        assert e["id"] == f"{e['name']}@{e['id'].split('@')[1]}"
        assert {"happened", "pinned"} <= e.keys()
        if "start" in e:
            assert e["started"] == (e["start"] <= s["now"]) and e["start"] < e["end"]
            assert {"before", "after", "changed"} <= e.keys()
    judo = entry(s, JUDO)
    assert (judo["start"], judo["end"], judo["before"], judo["after"]) == (f"{MON} 16:45", f"{MON} 18:15", 15, 30)
    assert judo["started"] and judo["happened"] and not judo["pinned"] and not judo["changed"]


def test_the_state_describes_each_event_in_full(app):
    app.add(EXACT)
    wants = {w["name"]: w for w in app.state()["desiderata"]}
    assert list(wants) == ["sleep", "work", "chess", "judo", "call", "tidying", "dentist"]  # in the file's order
    assert wants["judo"] == {"name": "judo", "when": ["Mon 16:45", "Wed 16:45", "Fri 16:45"], "minutes": 90, "min_minutes": 60,
                            "slide": 3 * DAY, "priority": 60, "fixed": False, "before": 15, "after": 30, "gap": 1200,
                            "once": False, "follows": None} | {k: v for k, v in wants["judo"].items() if k not in FIELDS}
    call, work, dentist = wants["call"], wants["work"], wants["dentist"]
    assert (call["min_minutes"], call["before"], call["after"], call["gap"]) == (60, 0, 0, 0)  # the defaults, filled in
    assert work["fixed"] and work["priority"] is None and work["min_minutes"] == work["minutes"] == 510
    assert dentist["once"] and dentist["when"] == [f"{TUE} 14:00"]


FIELDS = {"name", "when", "minutes", "min_minutes", "slide", "priority", "fixed", "before", "after", "gap", "once", "follows"}


def test_a_moved_event_says_what_was_wanted(app):
    app.do("now", now=f"{MON} 16:00")
    judo = entry(app.do("edit", id=f"work@{MON}", end=f"{MON} 17:30"), JUDO)
    assert judo["changed"] and judo["start"] == f"{MON} 17:45"
    assert (judo["ideal"], judo["ideal_minutes"]) == (f"{MON} 16:45", 90)


def test_an_event_that_doesnt_fit_is_listed_without_a_time(app):
    app.do("now", now=f"{TUE} 19:30")
    s = app.do("edit", id=f"call@{TUE}", end=f"{TUE} 21:00")  # covers chess
    assert "start" not in entry(s, f"chess@{TUE}") and entry(s, f"chess@{TUE}")["name"] == "chess"


def test_a_missed_or_pinned_event_says_so(app):
    app.do("now", now=f"{MON} 17:00")
    s = app.do("edit", id=f"work@{MON}", happened=False)
    assert entry(s, f"work@{MON}")["happened"] is False and entry(s, f"work@{MON}")["start"] == f"{MON} 08:00"
    s = app.do("edit", id=f"judo@{WED}", pinned=True)
    assert entry(s, f"judo@{WED}")["pinned"] is True


# ---- Refusals

REFUSED = {
    "end before start": ("edit", {"id": JUDO, "start": f"{MON} 19:00", "end": f"{MON} 18:00"}),
    "move into the past": ("edit", {"id": f"judo@{WED}", "start": f"{MON} 09:00", "end": f"{MON} 10:30"}),
    "end of something not started": ("edit", {"id": f"judo@{WED}", "end": f"{WED} 19:00"}),
    "nothing to change": ("edit", {"id": JUDO}),
    "taken name": ("desiderata", {"name": None, "event": {**PIANO, "name": "judo"}}),
    "unknown event": ("desiderata", {"name": "nothing", "event": PIANO}),
    "no priority": ("desiderata", {"name": None, "event": {**PIANO, "priority": None}}),
    "shortest over length": ("desiderata", {"name": None, "event": {**PIANO, "min_minutes": 60}}),
    "bad weekday": ("desiderata", {"name": None, "event": {**PIANO, "when": ["Someday 17:00"]}}),
    "bad time": ("desiderata", {"name": None, "event": {**PIANO, "when": ["Mon 25:00"]}}),
    "twice on a day": ("desiderata", {"name": None, "event": {**PIANO, "when": ["Mon 17:00", "daily 12:00"]}}),
    "no such date": ("desiderata", {"name": None, "event": {**EXACT, "when": ["2026-02-31 14:00"]}}),
    "one-off in the past": ("desiderata", {"name": None, "event": {**EXACT, "when": [f"{MON} 09:00"]}}),
    "delete nothing": ("desiderata", {"name": None, "event": None}),
}
BAD_FIELDS = {
    "empty name": {"name": ""},
    "long name": {"name": "x" * 41},
    "too short": {"minutes": 2, "min_minutes": 2},
    "too long": {"minutes": 1500},
    "moves too far": {"slide": 30 * DAY},
    "no times": {"when": []},
}
BAD_DATES = {
    "now, a word": ("now", {"now": "tomorrow"}),
    "now, no such day": ("now", {"now": "2026-02-31 14:00"}),
    "start": ("edit", {"id": f"judo@{WED}", "start": "2026-12-16 25:00", "end": f"{WED} 19:00"}),
    "end": ("edit", {"id": JUDO, "end": "late"}),
    "end, only a date": ("edit", {"id": JUDO, "end": TUE}),  # taken as midnight, and written without a time
}


@pytest.fixture
def evening(app):
    app.do("now", now=f"{MON} 17:00")
    return app


@pytest.mark.parametrize("why", REFUSED)
def test_a_refusal_says_why_and_changes_nothing(evening, why):
    path, body = REFUSED[why]
    assert_refused(evening, lambda: evening.post(path, **body))


def test_an_unknown_entry_is_refused(evening):
    assert_refused(evening, lambda: evening.post("edit", id="nothing@2026-12-14", end=f"{MON} 18:00"), readable=False)


@pytest.mark.parametrize("why", BAD_FIELDS)
def test_a_value_out_of_bounds_changes_nothing(evening, why):
    assert_refused(evening, lambda: evening.add(PIANO, **BAD_FIELDS[why]), readable=False)


@pytest.mark.parametrize("why", BAD_FIELDS)
def test_a_value_out_of_bounds_is_refused_with_a_reason(evening, why):
    assert_refused(evening, lambda: evening.add(PIANO, **BAD_FIELDS[why]))


@pytest.mark.parametrize("which", BAD_DATES)
def test_a_malformed_date_is_refused_with_a_reason(evening, which):
    path, body = BAD_DATES[which]
    assert_refused(evening, lambda: evening.post(path, **body))


def pin_two_judos_too_close(app):
    app.do("edit", id=JUDO, start=f"{MON} 20:00", end=f"{MON} 21:30")
    app.do("edit", id=JUDO, pinned=True)
    app.do("edit", id=f"judo@{WED}", pinned=True)
    return lambda: app.post("edit", id=f"judo@{WED}", start=f"{TUE} 15:30", end=f"{TUE} 17:00")


def test_two_pins_can_be_closer_than_their_gap(app):
    """The gap binds the planner. Where you put them yourself is up to you."""
    s = pin_two_judos_too_close(app)().json()
    assert [entry(s, id)["start"] for id in (JUDO, f"judo@{WED}")] == [f"{MON} 20:00", f"{TUE} 15:30"]
    app.want("judo", gap=2 * DAY)
    assert [entry(app.state(), id)["start"] for id in (JUDO, f"judo@{WED}")] == [f"{MON} 20:00", f"{TUE} 15:30"]


@pytest.mark.parametrize("mistake", ['\n[[event]\nname = "x"\n', '\n[[event]]\nname = "judo"\nwhen = ["Mon 09:00"]\nminutes = "1h"\n'],
                         ids=["a typo", "the same name twice on a day"])
def test_a_mistake_in_a_hand_edit_is_explained(app, mistake):
    app.desiderata.write_text(WEEK + mistake)
    r = app.http.get("/api/state")
    assert r.headers["content-type"].startswith("application/json"), r.text
    assert_readable(r.json()["detail"])


# ---- A miss stays missed (bug 1)

LATER_EDITS = [
    lambda app: app.do("edit", id=f"work@{MON}", end=f"{MON} 16:35"),
    lambda app: app.want("tidying", priority=25),
    lambda app: app.add(PIANO),
    lambda app: app.do("edit", id=f"work@{MON}", end=f"{MON} 16:30"),
]


def test_undoing_a_skip_gives_the_slot_back(app):
    app.do("now", now=f"{MON} 12:00")
    app.do("edit", id=JUDO, happened=False)
    app.do("undo")
    app.want("tidying", priority=25)
    assert entry(app.state(), JUDO)["start"] == f"{MON} 16:45"


@pytest.mark.parametrize("now", [f"{MON} 12:00", f"{MON} 17:00"], ids=["skipped", "missed"])
def test_a_skipped_or_missed_event_never_returns_to_its_slot(app, now):
    app.do("now", now=now)
    slot = span(entry(app.state(), JUDO))
    judo = entry(app.do("edit", id=JUDO, happened=False), JUDO)
    assert not overlap(span(judo), slot), "even the first plan"
    for later in LATER_EDITS:
        later(app)
        judos = [e for e in app.state()["entries"] if e["name"] == "judo" and "start" in e and e["happened"]]
        assert not any(overlap(span(e), slot) for e in judos)


# ---- Cancelling one event: it isn't made up

@pytest.mark.parametrize("now", [f"{MON} 12:00", f"{MON} 17:00"], ids=["coming up", "started"])
@pytest.mark.parametrize("id", [JUDO, f"work@{MON}"], ids=["can move", "never moves"])
def test_a_cancelled_event_is_not_planned_again(app, id, now):
    app.do("now", now=now)
    slot = span(entry(app.state(), id))
    app.do("edit", id=id, cancelled=True)
    for later in [lambda app: app.want("tidying", priority=25), lambda app: app.add(PIANO), lambda app: app.do("now", now=f"{TUE} 12:00")]:
        later(app)
        e = entry(app.state(), id)
        assert not e["happened"] and span(e) == slot


def test_a_cancelled_event_frees_its_time_and_only_that_day(app):
    app.do("now", now=f"{MON} 12:00")
    app.do("edit", id=JUDO, cancelled=True)
    app.add(NEAR)
    assert entry(app.state(), f"errand@{MON}")["start"] == f"{MON} 17:00"
    assert entry(app.state(), f"judo@{WED}")["happened"]


@pytest.mark.parametrize("bring_back", [{"happened": True}, {"start": f"{MON} 18:00", "end": f"{MON} 19:30"}], ids=["put back", "dragged"])
def test_a_cancelled_event_can_be_brought_back(app, bring_back):
    app.do("now", now=f"{MON} 12:00")
    app.do("edit", id=JUDO, cancelled=True)
    judo = entry(app.do("edit", id=JUDO, **bring_back), JUDO)
    assert judo["happened"] and judo["start"] == bring_back.get("start", f"{MON} 16:45")
    later = entry(app.do("edit", id=JUDO, happened=False), JUDO)  # it isn't remembered as cancelled
    assert later["happened"] and later["start"] > judo["start"]


def test_a_cancelled_one_off_is_done_with(app):
    app.do("now", now=f"{MON} 16:55")
    app.do("edit", id=JUDO, cancelled=True)
    app.add(NEAR)
    app.do("now", now=f"{MON} 17:10")
    s = app.do("edit", id=f"errand@{MON}", cancelled=True)
    assert "errand" not in [w["name"] for w in s["desiderata"]]
    assert app.add(NEAR, when=[f"{WED} 12:00"]).status_code == 200  # so its name is free


# ---- The plan keeps reaching two weeks ahead (bug 2)

def planned_until(state):
    return max(clock(e["start"]) for e in state["entries"] if "start" in e and not e.get("unplanned"))


def test_the_plan_always_reaches_two_weeks_ahead(app):
    for days in [1, 2, 3, 10, 30]:
        now = clock(f"{MON} 12:00") + days * DAY
        app.do("now", now=fmt(now))
        s = app.state()
        assert planned_until(s) >= now + 13 * DAY
        nights = {e["start"] for e in s["entries"] if e["name"] == "sleep"}
        assert {fmt(clock(f"{MON} 22:00") + d * DAY) for d in range(days, days + 13)} <= nights


def test_a_one_off_added_far_ahead_is_there_on_its_day(app):
    far = "2027-01-06"
    app.add(EXACT, when=[f"{far} 14:00"])
    for now in [f"{far} 13:00", f"{far} 14:30", f"{far} 20:00"]:
        app.do("now", now=now)
        assert entry(app.state(), f"dentist@{far}")["start"] == f"{far} 14:00"


@pytest.mark.parametrize("event", [EXACT, NEAR, {**EXACT, "when": [f"{MON} 17:00"]}, {**NEAR, "minutes": 10 * 60, "min_minutes": 10 * 60, "slide": 0},
                                   {**NEAR, "name": "judo"}, {**EXACT, "when": ["2026-12-01 14:00"]}, {**NEAR, "follows": f"call@{TUE}"}],
                         ids=["exact", "near", "over judo", "no room", "name taken", "past", "after another"])
def test_a_preview_is_what_adding_does_and_changes_nothing(app, event):
    app.do("now", now=f"{MON} 16:00")
    app.do("edit", id=f"judo@{WED}", cancelled=True)
    app.do("undo")  # so there's something to undo and something to redo
    before, state = app.files(), app.state()
    preview = app.post("preview", name=None, event=event)
    assert app.files() == before and app.state() == state
    assert set(p.name for p in app.live.parent.iterdir()) <= {"desiderata.toml", "live.toml", "live.bak.toml"}
    added = app.post("desiderata", name=None, event=event)
    says = [{k: v for k, v in r.json().items() if k != "report"} for r in (preview, added)]  # the report has how long the solve took
    assert preview.status_code == added.status_code and says[0] == says[1]


def test_reading_isnt_an_operation(app):
    """However far the plan is extended by a read, what's behind, pins, misses and the undo history stay."""
    app.do("now", now=f"{MON} 17:00")
    app.do("edit", id=JUDO, end=f"{MON} 18:45")
    app.do("edit", id=f"work@{MON}", happened=False)
    app.do("edit", id="tidying@2026-12-26", start="2026-12-27 12:00", end="2026-12-27 15:00")
    app.do("edit", id="tidying@2026-12-26", pinned=True)
    app.do("now", now=f"{TUE} 09:00")
    app.do("now", now="2026-12-18 12:00")
    app.do("undo")
    app.do("undo")
    s = app.do("redo")
    first = app.state()
    assert (first["undo"], first["redo"]) == (s["undo"], s["redo"]) == ("change current event",) * 2
    for id, e in {e["id"]: e for e in s["entries"]}.items():
        if e.get("pinned") or not e["happened"] or e.get("started"):
            assert entry(first, id) == e
    assert entry(first, "tidying@2026-12-26")["pinned"] and not entry(first, f"work@{MON}")["happened"]
    files = app.files()
    assert app.state() == first and app.files() == files


# ---- Start over (bug 3)

def assert_still_coming_or_listed(state, name):
    found = [e for e in state["entries"] if e["name"] == name]
    assert found, "it's gone"
    assert all("start" not in e or e["start"] >= state["now"] for e in found), "it's planned in the past"


def test_start_over_keeps_a_one_off_still_to_come(app):
    app.add(NEAR, minutes=600, min_minutes=600)  # wanted Monday 17:00: only the weekend has room
    s = app.do("now", now=f"{TUE} 12:00")
    assert_still_coming_or_listed(s, "errand")
    assert_still_coming_or_listed(app.do("reset"), "errand")


def test_start_over_never_plans_a_pending_one_off_in_the_past(app):
    app.do("now", now=f"{TUE} 17:05")
    app.add(NEAR, when=[f"{TUE} 17:05"])
    assert_still_coming_or_listed(app.state(), "errand")
    assert_still_coming_or_listed(app.do("reset"), "errand")


def test_start_over_puts_the_usual_week_back(app):
    app.do("edit", id=f"call@{TUE}", start=f"{WED} 12:00", end=f"{WED} 13:00")
    app.do("edit", id=f"work@{TUE}", pinned=False)
    s = app.do("reset")
    assert entry(s, f"call@{TUE}")["start"] == f"{TUE} 18:00" and entry(s, f"work@{TUE}")["fixed"]


@pytest.mark.parametrize("event", [EXACT, {**NEAR, "when": [f"{TUE} 19:00"]}], ids=["exactly then", "as near as possible"])
@pytest.mark.parametrize("pin", [False, True], ids=["", "and pinned"])
def test_start_over_keeps_an_added_event_where_you_moved_it(app, event, pin):
    """Also when the day it was first added for is behind us: an appointment must never get lost."""
    app.add(event)
    id = f"{event['name']}@{TUE}"
    app.do("edit", id=id, start="2026-12-17 17:00", end="2026-12-17 17:45")
    if pin:
        app.do("edit", id=id, pinned=True)
    app.do("now", now=f"{WED} 12:00")
    before = entry(app.state(), id)
    assert entry(app.do("reset"), id) == before and before["start"] == "2026-12-17 17:00"
    app.want("tidying", priority=25)
    assert entry(app.state(), id) == before


def test_start_over_keeps_an_added_event_pinned_or_unpinned(app):
    app.add(NEAR, when=[f"{TUE} 10:00"])  # during work, so it goes somewhere else
    app.add(EXACT)
    app.do("edit", id=f"errand@{TUE}", pinned=True)
    app.do("edit", id=f"dentist@{TUE}", pinned=False)
    before = app.state()
    s = app.do("reset")
    for id in (f"errand@{TUE}", f"dentist@{TUE}"):
        assert entry(s, id) == entry(before, id)
    assert entry(s, f"errand@{TUE}")["pinned"] and not entry(s, f"dentist@{TUE}")["fixed"]


# ---- Every event is changed the same way, whether it's weekly or added

def test_an_added_event_shows_the_time_you_moved_it_to(app):
    """There's only one of it, so what its card says is where it's wanted now. The file still has what you first asked for."""
    app.add(EXACT)
    text = app.desiderata.read_bytes()
    app.do("edit", id=f"dentist@{TUE}", start=f"{WED} 11:00", end=f"{WED} 11:45")
    assert app.desiderata.read_bytes() == text
    dentist = next(w for w in app.state()["desiderata"] if w["name"] == "dentist")
    assert (dentist["when"], dentist["minutes"], dentist["min_minutes"]) == ([f"{WED} 11:00"], 45, 45)


@pytest.mark.parametrize("event", [EXACT, {**NEAR, "when": [f"{TUE} 19:00"]}], ids=["exactly then", "as near as possible"])
def test_after_moving_an_added_event_its_card_changes_only_what_you_change(app, event):
    name, id, there = event["name"], f"{event['name']}@{TUE}", (f"{WED} 19:00", f"{WED} 19:45")
    app.add(event)
    app.do("edit", id=id, start=there[0], end=there[1])
    app.do("edit", id=id, pinned=True)
    at = lambda: next((e["start"], e["end"], e["pinned"]) for e in app.state()["entries"] if e["name"] == name)
    assert app.want(name, before=15).status_code == 200
    assert at() == (*there, True)
    assert app.want(name, minutes=60, min_minutes=60).status_code == 200  # which is what the file already says
    assert at() == (there[0], f"{WED} 20:00", True)
    assert app.want(name, when=["2026-12-17 19:00"]).status_code == 200
    assert at()[:2] == ("2026-12-17 19:00", "2026-12-17 20:00")


def test_after_moving_an_added_event_making_it_exact_keeps_it_there(app):
    app.add(NEAR, when=[f"{TUE} 19:00"])
    app.do("edit", id=f"errand@{TUE}", start=f"{WED} 19:00", end=f"{WED} 19:30")
    app.do("now", now=f"{WED} 12:00")  # what the file says is past by now
    assert app.want("errand", fixed=True, priority=None, slide=0).status_code == 200
    errand = next(e for e in app.state()["entries"] if e["name"] == "errand")
    assert (errand["start"], errand["end"], errand["fixed"]) == (f"{WED} 19:00", f"{WED} 19:30", True)


# ---- An added event can come after another one

FOLDING = {**NEAR, "name": "folding", "minutes": 30, "min_minutes": 30, "priority": 100}


def folding(state):
    return next(e for e in state["entries"] if e["name"] == "folding")


def after(app, id, **changes):
    r = app.add(FOLDING, follows=id, **changes)
    assert r.status_code == 200, r.text
    return r.json()


def its_card(app):
    return next(w for w in app.state()["desiderata"] if w["name"] == "folding")


@pytest.mark.parametrize("id, before", [(f"call@{TUE}", 0), (f"chess@{TUE}", 10), ("errand@2026-12-14", 0)], ids=["weekly", "never moves", "added"])
def test_an_event_can_come_after_any_other(app, id, before):
    app.add(NEAR)
    other = entry(app.state(), id)
    s = after(app, id, before=before)
    assert entry(s, id) == other  # it isn't moved for it, though that matters more
    start = fmt(clock(other["end"]) + before)
    assert folding(s)["start"] == start and folding(s)["id"] == f"folding@{start[:10]}"
    assert (its_card(app)["follows"], its_card(app)["when"], its_card(app)["fixed"]) == (id, [start], False)


def test_it_follows_the_other_one_wherever_that_goes(app):
    after(app, f"call@{TUE}")
    app.do("edit", id=f"call@{TUE}", start=f"{WED} 19:00", end=f"{WED} 20:00")
    assert folding(app.state())["start"] == f"{WED} 20:00"
    assert its_card(app)["follows"] == f"call@{TUE}"


def test_it_still_comes_after_one_whose_name_or_time_changed(app):
    app.add(NEAR, when=[f"{TUE} 19:00"], minutes=45, min_minutes=45)
    after(app, f"errand@{TUE}")
    app.want("errand", name="shopping")
    assert its_card(app)["follows"] == f"shopping@{TUE}"
    s = app.want("shopping", when=[f"{WED} 19:00"]).json()
    assert its_card(app)["follows"] == f"shopping@{WED}"
    assert folding(s)["start"] == entry(s, f"shopping@{WED}")["end"]
    app.do("undo")
    assert its_card(app)["follows"] == f"shopping@{TUE}"


def test_it_still_comes_after_a_weekly_one_that_was_renamed(app):
    after(app, f"call@{TUE}")
    app.want("call", name="chat")
    assert its_card(app)["follows"] == f"chat@{TUE}"


@pytest.mark.parametrize("gone", [lambda app: app.do("edit", id=f"call@{TUE}", cancelled=True),
                                  lambda app: app.do("desiderata", name="call", event=None)], ids=["cancelled", "deleted"])
def test_it_stays_about_where_it_was_when_the_other_one_is_off(app, gone):
    was = folding(after(app, f"call@{TUE}"))
    assert folding(gone(app)) == was


def test_dragging_it_asks_for_a_time_instead(app):
    after(app, f"call@{TUE}")
    s = app.do("edit", id=f"folding@{TUE}", start=f"{TUE} 17:00", end=f"{TUE} 17:30")
    assert folding(s)["start"] == f"{TUE} 17:00" and its_card(app)["follows"] is None
    s = app.want("folding", follows=f"call@{TUE}").json()  # and it can be put back behind it
    assert folding(s)["start"] == f"{TUE} 19:00" and its_card(app)["follows"] == f"call@{TUE}"


def test_an_added_event_can_be_made_to_come_after_another_and_no_longer(app):
    app.add(EXACT)
    s = app.want("dentist", fixed=False, priority=50, slide=DAY, follows=f"chess@{TUE}").json()
    assert s["undo"] == "dentist: after chess, can move now" and entry(s, f"dentist@{TUE}")["start"] == f"{TUE} 21:00"
    s = app.want("dentist", follows=None, when=[f"{WED} 19:00"]).json()
    assert entry(s, f"dentist@{WED}")["start"] == f"{WED} 19:00" and b"follows" not in app.desiderata.read_bytes()


def test_its_length_can_change_while_it_comes_after(app):
    after(app, f"call@{TUE}")
    s = app.want("folding", minutes=45, min_minutes=45).json()
    assert span(folding(s)) == (clock(f"{TUE} 19:00"), clock(f"{TUE} 19:45")) and its_card(app)["follows"] == f"call@{TUE}"


def test_start_over_keeps_what_comes_after_what(app):
    after(app, f"call@{TUE}")
    app.do("edit", id=f"call@{TUE}", start=f"{TUE} 18:30", end=f"{TUE} 19:30")
    assert folding(app.do("reset"))["start"] == f"{TUE} 19:00"  # the call is back at 18:00


def test_what_cant_come_after_is_refused_and_says_why(app):
    assert_refused(app, lambda: app.add(FOLDING, follows=f"nothing@{TUE}"))
    assert_refused(app, lambda: app.add(PIANO, follows=f"call@{TUE}"))  # every week
    app.do("edit", id=f"call@{TUE}", cancelled=True)
    assert_refused(app, lambda: app.add(FOLDING, follows=f"call@{TUE}"))
    after(app, f"chess@{TUE}")
    app.add(NEAR, follows=f"folding@{TUE}")
    assert_refused(app, lambda: app.want("folding", follows=f"errand@{TUE}"))  # each after the other
    assert_refused(app, lambda: app.want("folding", follows=f"folding@{TUE}"))


# ---- Added events further ahead than the plan reaches can be changed too

FAR, BEFORE_FAR, AFTER_FAR = "2027-03-01", "2027-01-20", "2027-03-20"
FAR_CHANGES = {  # {what: (which kinds, the request, what must then be true of the entry)}
    "moved later": ("exact near", {"start": f"{AFTER_FAR} 14:00", "end": f"{AFTER_FAR} 15:00"}, lambda e: e["start"] == f"{AFTER_FAR} 14:00"),
    "moved earlier": ("exact near", {"start": f"{BEFORE_FAR} 19:00", "end": f"{BEFORE_FAR} 20:00"}, lambda e: e["start"] == f"{BEFORE_FAR} 19:00"),
    "pinned": ("near", {"pinned": True}, lambda e: e["pinned"] and e["start"] == f"{FAR} 19:00"),
    "unpinned": ("exact", {"pinned": False}, lambda e: not e["fixed"] and e["start"] == f"{FAR} 19:00"),
    "cancelled": ("exact near", {"cancelled": True}, lambda e: not e["happened"]),
    "later": ("near", {"happened": False}, lambda e: e["happened"] and e["start"] >= f"{FAR} 20:00"),
}


@pytest.mark.parametrize("kind, what", [(kind, what) for what, (kinds, _, _) in FAR_CHANGES.items() for kind in kinds.split()])
def test_an_added_event_far_ahead_can_be_changed(app, kind, what):
    _, change, holds = FAR_CHANGES[what]
    event = {**{"exact": EXACT, "near": NEAR}[kind], "when": [f"{FAR} 19:00"]}
    app.add(event)
    before, id = app.everything(), f"{event['name']}@{FAR}"
    assert holds(entry(app.do("edit", id=id, **change), id))
    app.want("tidying", priority=25)  # and it isn't forgotten by later plans
    assert holds(entry(app.state(), id))
    app.do("now", now="2027-01-10 12:00")
    assert holds(entry(app.state(), id))
    for _ in range(3):
        app.do("undo")
    assert app.everything() == before


def test_a_far_event_put_back_is_as_it_was(app):
    app.add(NEAR, when=[f"{FAR} 19:00"])
    app.do("edit", id=f"errand@{FAR}", cancelled=True)
    e = entry(app.do("edit", id=f"errand@{FAR}", happened=True), f"errand@{FAR}")
    assert e["happened"] and e["start"] == f"{FAR} 19:00"


# ---- Names (bug 4)

ODD_NAMES = ['the "judo"', "a\\b", "me@home", "piano\u00a0class", "piano\u00adclass", "piano\x7fclass"]


def assert_readable_files(app):
    for text in app.files():
        tomllib.loads(text.decode())


@pytest.mark.parametrize("name", ["café", "跑步", "🎹 piano", "D&D", "yoga / logic", "a, b", "call #2"])
def test_an_unusual_name_works(app, name):
    s = app.add(PIANO, name=name).json()
    assert entry(s, f"{name}@2026-12-17")["start"] == "2026-12-17 17:00"
    assert_readable_files(app)
    assert app.want(name, priority=41).status_code == 200
    app.do("edit", id=f"{name}@2026-12-17", happened=False)
    assert name in [w["name"] for w in app.state()["desiderata"]]


def test_an_apostrophe_in_a_name_works(app):
    r = app.add(PIANO, name="tutor's call")
    assert r.status_code == 200, r.text
    assert entry(app.state(), "tutor's call@2026-12-17")["start"] == "2026-12-17 17:00"
    assert app.want("call", name="dad's call").status_code == 200
    assert_readable_files(app)


@pytest.mark.parametrize("name", ODD_NAMES, ids=ascii)
def test_a_name_is_accepted_and_works_or_is_refused_with_a_reason(app, name):
    before = app.files()
    r = app.add(PIANO, name=name)
    if r.status_code == 200:
        assert entry(app.state(), f"{name}@2026-12-17")
        assert_readable_files(app)
    else:
        assert r.status_code == 400 and app.files() == before
        assert_readable(r.json()["detail"])


@pytest.mark.parametrize("name", ["tutor's call", "tutor\u2019s\u00a0call"], ids=ascii)
def test_a_hand_written_name_works(monkeypatch, tmp_path, name):
    app = start(monkeypatch, tmp_path, WEEK.replace('"call"', f'"{name}"'))
    id = f"{name}@{TUE}"
    assert entry(app.state(), id)["start"] == f"{TUE} 18:00"
    s = app.do("edit", id=id, start=f"{TUE} 18:30", end=f"{TUE} 19:30")
    assert entry(s, id)["start"] == f"{TUE} 18:30"
    app.do("undo")
    assert entry(app.state(), id)["start"] == f"{TUE} 18:00"


# ---- Correcting when a one-off began (bug 5)

@pytest.mark.parametrize("now", [f"{TUE} 19:45", f"{TUE} 19:10"],
    ids=["began later than planned", "hasn't begun yet"])
def test_correcting_a_one_off_keeps_the_event_it_overlaps(app, now):
    app.add(EXACT, name="drinks", when=[f"{TUE} 19:00"])
    app.do("now", now=now)
    s = app.do("edit", id=f"drinks@{TUE}", start=f"{TUE} 19:30", end=f"{TUE} 20:30")
    assert entry(s, f"drinks@{TUE}")["start"] == f"{TUE} 19:30"
    chess = entry(s, f"chess@{TUE}")
    assert (chess.get("start"), chess.get("end")) == (f"{TUE} 20:00", f"{TUE} 21:00")


# ---- Pinned over an event that never moves (bug 7)

WORK = (f"{TUE} 08:00", f"{TUE} 16:30")


@pytest.mark.parametrize("at", ["07:30", "10:00", "15:45"])
def test_an_event_pinned_over_work_leaves_the_rest_of_work(app, at):
    s0 = clock(f"{TUE} {at}")
    app.do("edit", id=f"judo@{WED}", pinned=True)
    s = app.do("edit", id=f"judo@{WED}", start=fmt(s0), end=fmt(s0 + 90))
    work = entry(s, f"work@{TUE}")
    assert entry(s, f"judo@{WED}")["start"] == f"{TUE} {at}" and (work.get("start"), work.get("end")) == WORK
    app.do("now", now=fmt(s0 + 5))  # and it stays there once the dragged event has begun
    app.want("tidying", priority=25)
    work = entry(app.state(), f"work@{TUE}")
    assert (work.get("start"), work.get("end")) == WORK


def test_an_event_pinned_over_all_of_another_replaces_it(app):
    app.do("edit", id=f"judo@{WED}", pinned=True)
    s = app.do("edit", id=f"judo@{WED}", start=f"{TUE} 19:45", end=f"{TUE} 21:15")
    assert "start" not in entry(s, f"chess@{TUE}")


# ---- The past

def test_what_happened_stays_as_you_left_it(app):
    app.do("now", now=f"{MON} 23:00")
    app.do("edit", id=f"work@{MON}", start=f"{MON} 09:10", end=f"{MON} 16:20")
    app.do("edit", id=JUDO, end=f"{MON} 18:40")
    app.do("edit", id=f"sleep@{MON}", start=f"{MON} 22:40", end=f"{TUE} 06:50")
    mine = past(app.state(), clock(f"{MON} 23:00"))
    assert mine[f"work@{MON}"] == (f"{MON} 09:10", f"{MON} 16:20")
    for now in [f"{TUE} 12:00", f"{WED} 12:00", "2026-12-25 12:00"]:
        app.do("now", now=now)
        assert app.want("work", when=["weekdays 10:00"], minutes=400, min_minutes=400).status_code == 200
        assert app.want("tidying", priority=25).status_code == 200
        app.do("edit", id="tidying@2026-12-26", happened=False)
        assert mine.items() <= past(app.state(), clock(now)).items()
        app.do("undo")
        app.do("undo")


def test_deleting_or_changing_an_event_keeps_what_already_happened(app):
    app.do("now", now=f"{TUE} 12:00")
    assert app.want("judo", when=["Wed 12:15"]).status_code == 200
    assert entry(app.state(), JUDO)["start"] == f"{MON} 16:45"
    s = app.do("desiderata", name="judo", event=None)
    assert [(e["start"], e["end"]) for e in s["entries"] if e["name"] == "judo"] == [(f"{MON} 16:45", f"{MON} 18:15")]


def test_deleting_an_event_takes_its_pins_off_the_plan(app):
    app.do("edit", id=f"judo@{WED}", start=f"{WED} 18:00", end=f"{WED} 19:30")
    s = app.do("desiderata", name="judo", event=None)
    assert not [e for e in s["entries"] if e["name"] == "judo"]


def test_reusing_a_deleted_events_name_keeps_its_record(app):
    app.do("now", now=f"{TUE} 23:00")
    app.do("desiderata", name="chess", event=None)
    app.want("call", name="chess")  # refusing would do too
    shown = [(e["start"], e["end"]) for e in app.state()["entries"] if "start" in e]
    assert (f"{TUE} 18:00", f"{TUE} 19:00") in shown and (f"{TUE} 20:00", f"{TUE} 21:00") in shown
