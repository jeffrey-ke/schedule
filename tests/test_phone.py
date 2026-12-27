"""The phone's JavaScript against the Python it was translated from. The other tests run on both (conftest.py);
these compare the two directly, on the same input."""
import base64
import copy
import json
import random
import tomllib

import pytest
from ortools.sat import cp_model_pb2
from ortools.sat.python import cp_model

import conftest
import server
import test_operations
import test_plan_rules
from plan_rules import cost
from solve import clock, fmt
from test_plan_rules import CANCELLED, SCENARIOS, START, at, edit, event, happened, plus


@pytest.fixture(autouse=True)
def both():
    conftest.needs_phone()


def tidy(problem):
    """A problem as plain text, with each sum's terms in the order of its variables and none that are zero."""
    p = cp_model_pb2.CpModelProto()
    p.ParseFromString(problem)
    sums = [p.objective]
    for c in p.constraints:
        sums += [c.linear] if c.HasField("linear") else [c.interval.start, c.interval.size, c.interval.end] if c.HasField("interval") else []
    for s in sums:
        terms = sorted((v, k) for v, k in zip(s.vars, s.coeffs) if k)
        del s.vars[:], s.coeffs[:]
        s.vars.extend(v for v, _ in terms)
        s.coeffs.extend(k for _, k in terms)
    return str(p)


@pytest.fixture
def problem(monkeypatch, tmp_path):
    """problem(desiderata, live, now) -> (the problem Python gives the solver, its plan)"""
    real, path = cp_model.CpSolver.solve, tmp_path / "problem.pb"

    def solve(self, model, *args):
        model.export_to_file(str(path))
        return real(self, model, *args)
    monkeypatch.setattr(cp_model.CpSolver, "solve", solve)

    def problem(desiderata, live, now):
        plan = conftest.python["solve"](desiderata, live, clock(now), log=lambda line: None)
        return path.read_bytes(), plan
    return problem


def assert_same(problem, desiderata, live, now):
    """Both give the solver exactly the same problem, so any difference left is the solver's choice between equals.
    Returns Python's plan."""
    built, plan = problem(desiderata, live, now)
    phone = conftest.phone("solve", desiderata=desiderata, live=live, now=clock(now), horizon=14)
    assert tidy(base64.b64decode(phone["problem"])) == tidy(built)
    assert [e["id"] for e in phone["entries"]] == [e["id"] for e in plan]
    if phone["lines"][-1].strip().startswith("OPTIMAL"):
        assert cost(desiderata, live, now, phone["entries"]) <= cost(desiderata, live, now, plan)
    return plan


@pytest.mark.parametrize("name", SCENARIOS)
def test_both_give_the_solver_the_same_problem(problem, name):
    desiderata, *steps = SCENARIOS[name]
    out = assert_same(problem, desiderata, [], START)
    for now, changes, *events in steps:
        desiderata = plus(desiderata, *events)
        out = assert_same(problem, desiderata, edit(out, changes), now)


@pytest.mark.parametrize("which", ["OPTION_A", "TIGHT", "OWLS"])
def test_the_same_problem_through_a_week_of_random_edits(problem, which):
    rnd, now, live, desiderata = random.Random(which), clock(START), [], getattr(test_plan_rules, which)
    for step in range(10):
        live = copy.deepcopy(assert_same(problem, desiderata, live, fmt(now)))
        now += rnd.choice([45, 200, 500, 900])
        near = [e for e in live if happened(e) and abs(clock(e["start"]) - now) < 2880]
        e = rnd.choice(near)
        e.update(rnd.choice([{"happened": False}, CANCELLED, {"pinned": True}, {"pinned": False}, test_plan_rules.to(e["start"][:10], "20:00", "20:50"), {"end": fmt(clock(e["end"]) + 60)}]))
        if step % 3 == 0:
            desiderata = plus(desiderata, event(f"errand{step}", fmt(now + 60), 40, slide="2d", before="10m", priority=rnd.randint(0, 100)))


# ---- Operations: the same request, the same reply and the same files

def untimed(status, body):
    """Without how long the solve took, or whether there was time to prove that no plan is cheaper."""
    if "report" in body:
        body = {**body, "report": [line.split(", ")[1] if ", cost " in line else line for line in body["report"]]}
    return status, body


def with_python(app, path, body):
    r = app.post(path, **body)
    return untimed(r.status_code, r.json())


def snapshot():
    S = server.S
    return {**{k: conftest.read(S[k]) for k in ("desiderata", "live")}, "backup": conftest.read(S["live"].with_suffix(".bak.toml")),
            "simulated": S["simulated"], "report": S["report"], "undo": [], "redo": []}


@pytest.mark.parametrize("seed", range(100, 112))
def test_any_operation_gives_the_same_reply_and_files(monkeypatch, tmp_path, seed):
    """Each one starts from Python's state, so one choice between equal plans doesn't spoil the rest."""
    app, rnd, compared = test_operations.start(monkeypatch, tmp_path), random.Random(seed), 0
    for _ in range(15):
        path, body, _ = test_operations.random_operation(rnd, app.state())
        before = snapshot()
        mine = conftest.phone("operate", state=before, path=f"/api/{path}", body=body, now=0)
        status, reply = with_python(app, path, body)
        after = snapshot()
        got_status, got = untimed(mine["status"], mine["body"])
        assert got_status == status, (path, body, got, reply)
        if status != 200:
            assert got == reply, (path, body)
            assert mine["state"] == before
            continue
        assert mine["state"]["desiderata"] == after["desiderata"], (path, body)
        if mine["state"]["live"] != after["live"]:  # allowed only if the plan costs the same
            assert price(before, mine["state"]) == price(before, after), (path, body)
            continue
        got["redo"], reply["redo"], got["undo"], reply["undo"] = None, None, got["undo"] or reply["undo"], reply["undo"]
        assert got == reply, (path, body)
        assert mine["state"]["backup"] == after["backup"]
        compared += 1
    assert compared >= 5


def price(before, after):
    """What the plan costs next to the one before it, from the README's formula."""
    old, new = (tomllib.loads(s["live"])["entry"] for s in (before, after))
    now = fmt(after["simulated"])
    return cost(tomllib.loads(after["desiderata"]), old, now, new)


def test_a_state_survives_being_saved(monkeypatch, tmp_path):
    """The phone keeps its whole state as JSON, undo history included."""
    app = test_operations.start(monkeypatch, tmp_path)
    state = {**snapshot()}
    for path, body in [("edit", {"id": "judo@2026-12-14", "cancelled": True}), ("desiderata", {"name": "call", "event": None}), ("undo", {}), ("undo", {})]:
        r = conftest.phone("operate", state=state, path=f"/api/{path}", body=body, now=0)
        assert r["status"] == 200, r
        state = json.loads(json.dumps(r["state"]))
    assert {k: state[k] for k in ("desiderata", "live")} == {k: snapshot()[k] for k in ("desiderata", "live")}
    assert len(state["redo"]) == 2 and app.state()["undo"] is None


def test_a_new_field_goes_right_below_its_event(monkeypatch, tmp_path):
    """Not below a comment about the next event, where Python's library can put it."""
    text = test_operations.WEEK.replace('[[event]]\nname = "call"', '# Ask first.\n[[event]]\nname = "call"')
    app = test_operations.start(monkeypatch, tmp_path, text)
    judo = next(w for w in app.state()["desiderata"] if w["name"] == "judo")
    r = conftest.phone("operate", state=snapshot(), path="/api/desiderata", body={"name": "judo", "event": {**judo, "fixed": True, "priority": None}}, now=0)
    assert 'gap = "20h"' not in r["state"]["desiderata"]
    assert 'after = "30m"\nfixed = true\n\n# Ask first.\n[[event]]\nname = "call"' in r["state"]["desiderata"]


# ---- Copies: the two files, in and out

EMPTY = {"desiderata": "", "live": None, "backup": None, "simulated": clock("2026-12-14 16:00"), "report": [], "undo": [], "redo": []}


def opened(state, *files, status=200):
    r = conftest.phone("operate", state=state, path="/api/open", body={"files": list(files)}, now=0)
    assert r["status"] == status, r["body"]
    return r["state"], r["body"]


def test_with_nothing_opened_yet_it_says_so():
    r = conftest.phone("operate", state=EMPTY, path="/api/state", body=None, now=0)
    assert r["status"] == 404 and r["state"] == EMPTY


def test_opening_the_rules_alone_plans_them_and_isnt_a_step_to_undo():
    state, shown = opened(EMPTY, test_operations.WEEK)
    assert state["desiderata"] == test_operations.WEEK and shown["undo"] is None
    assert any(e["id"] == "judo@2026-12-14" for e in shown["entries"])


def test_opening_both_files_in_any_order_keeps_the_plan_as_it_was(monkeypatch, tmp_path):
    app = test_operations.start(monkeypatch, tmp_path)
    app.do("now", now="2026-12-14 16:00")
    app.do("edit", id="work@2026-12-14", end="2026-12-14 18:00")
    want, live = app.files()
    for files in [(want, live), (live, want)]:
        state, _ = opened(EMPTY, *(f.decode() for f in files))
        assert (state["desiderata"], state["live"]) == (want.decode(), live.decode())


def test_opening_other_rules_plans_again_and_can_be_undone():
    state, _ = opened(EMPTY, test_operations.WEEK)
    other = test_operations.WEEK.replace("Wed 16:45", "Thu 16:45")
    after, shown = opened(state, other)
    assert shown["undo"] == "open a copy" and any(e["id"] == "judo@2026-12-17" for e in shown["entries"])
    undone = conftest.phone("operate", state=after, path="/api/undo", body={}, now=0)["state"]
    assert (undone["desiderata"], undone["live"]) == (state["desiderata"], state["live"])


GOOD = '[[entry]]\nid = "work@2026-12-14"\nstart = "2026-12-14 08:00"\nend = "2026-12-14 16:30"\n'


@pytest.mark.parametrize("files", [[], ["buy milk"], ['title = "x"'], [test_operations.WEEK] * 2, [test_operations.WEEK, "[[event]"],
                                   ['[[event]]\nname = "x"\n'], [GOOD.replace("work@2026-12-14", "work")], [GOOD.replace("16:30", "07:00")],
                                   [GOOD.replace("08:00", "soon")]],
                         ids=["none", "not TOML", "neither", "two of one kind", "a typo", "half an event", "bad id", "ends first", "bad time"])
def test_a_file_that_cant_be_used_changes_nothing_and_says_why(files):
    state, _ = opened(EMPTY, test_operations.WEEK)
    after, said = opened(state, *files, status=400)
    assert after == state
    test_operations.assert_readable(said["detail"])
