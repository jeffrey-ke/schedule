"""What tests/explain.py makes of a report: enough to see at once what moved, when and why."""
import json
import re
import subprocess
import sys

import conftest
import explain
from solve import clock

EMPTY = {"desiderata": "", "live": None, "backup": None, "report": [], "undo": [], "redo": []}
SUN = "2026-12-27"
WEEK = """
[[event]]
name = "sleep"
when = ["daily 01:00"]
minutes = "8h"
fixed = true

[[event]]
name = "judo"
when = ["Sun 10:00"]
minutes = "1h30m"
slide = "4h"
priority = 60
before = "15m"
"""


def soon(name, minutes, priority):
    return {"name": name, "when": [f"{SUN} 00:05"], "minutes": minutes, "min_minutes": minutes, "slide": 1440, "priority": priority,
            "fixed": False, "before": 0, "after": 0, "gap": 0}


def lived(steps, desiderata=WEEK, since=f"{SUN} 00:00"):
    """A week of someone who did these things: (time, path, body). -> the phone's state, and its record."""
    conftest.needs_phone()
    state, record = EMPTY, []
    for at, path, body in [(since, "/api/open", {"files": [desiderata]}), *steps]:
        reply = conftest.phone("operate", state=state, path=path, body=body, now=clock(at))
        step = conftest.phone("finished", step={"at": at, "path": path, "body": body}, before=state, after=reply)
        state, record = reply["state"], record + [step] * bool(step)
    return state, record


def report(state, record):
    return {"wrong": "it moved", "at": f"{SUN} 12:00", "version": "abc1234", "errors": [], "screen": {"text": "Schedule"},
            "steps": record, **{k: state[k] for k in ("desiderata", "live")}}


def said(state, record):
    text = "\n".join(explain.explain(report(state, record)))
    return {part.split("  ")[0]: part for part in text.split("\n\n")}


def test_it_says_which_change_moved_something_and_that_it_was_cheaper():
    state, record = lived([(f"{SUN} 00:05", "/api/desiderata", {"name": None, "event": soon("puzzle", 120, 50)}),
                           (f"{SUN} 00:07", "/api/desiderata", {"name": None, "event": soon("letters", 60, 40)})], WEEK.replace("Sun", "Sat"))
    step = said(state, record)[f"{SUN} 00:07"]
    assert "add letters" in step and f"new: letters@{SUN} at {SUN} 09:00" in step
    assert f"MOVED puzzle@{SUN}: {SUN} 09:00–11:00 -> {SUN} 10:00–12:00" in step
    held, moved = re.search(r"staying would cost ([\d,]+), and this costs ([\d,]+)", step).groups()
    assert int(held.replace(",", "")) > int(moved.replace(",", ""))


def test_it_says_which_rule_kept_something_from_staying():
    state, record = lived([(f"{SUN} 09:30", "/api/edit", {"id": f"sleep@{SUN}", "end": f"{SUN} 10:30"})])
    step = said(state, record)[f"{SUN} 09:30"]
    assert "sleep +90 min" in step and f"MOVED judo@{SUN}: {SUN} 10:00–11:30 -> {SUN} 10:45–12:15" in step
    assert "it couldn't stay, by this rule: overlap" in step


def test_it_goes_back_through_undo_and_shows_what_was_refused_or_never_finished():
    state, record = lived([(f"{SUN} 09:20", "/api/edit", {"id": f"judo@{SUN}", "start": f"{SUN} 12:00", "end": f"{SUN} 13:30"}),
                           (f"{SUN} 09:21", "/api/undo", {}),
                           (f"{SUN} 09:22", "/api/edit", {"id": f"judo@{SUN}", "start": f"{SUN} 09:00"}),
                           (f"{SUN} 09:23", "/api/state", None), (f"{SUN} 09:24", "/api/state", None)])
    steps = said(state, [*record, {"at": f"{SUN} 09:25", "path": "/api/state", "body": None}])
    assert f"MOVED judo@{SUN}: {SUN} 10:00–11:30 -> {SUN} 12:00–13:30" in steps[f"{SUN} 09:20"]
    assert f"Undo\n    MOVED judo@{SUN}: {SUN} 12:00–13:30 -> {SUN} 10:00–11:30" in steps[f"{SUN} 09:21"]
    assert "REFUSED (400): Can't move something into the past." in steps[f"{SUN} 09:22"]
    assert f"(just looking)\n    new: sleep@2027-01-10" in steps[f"{SUN} 09:23"]  # Undo took away the last day that had come within reach
    assert f"{SUN} 09:24" not in steps and "NEVER FINISHED" in steps[f"{SUN} 09:25"]
    assert "isn't in the record" not in str(steps)


def test_what_undo_still_knows_can_be_read_the_same_way():
    """A phone that had no record yet has that much."""
    state, _ = lived([(f"{SUN} 09:20", "/api/edit", {"id": f"judo@{SUN}", "start": f"{SUN} 12:00", "end": f"{SUN} 13:30"}),
                      (f"{SUN} 09:25", "/api/desiderata", {"name": None, "event": soon("puzzle", 60, 50)})])
    steps = said(state, conftest.phone("earlier", state=state))
    assert f"MOVED judo@{SUN}: {SUN} 10:00–11:30 -> {SUN} 12:00–13:30" in steps[f"{SUN} 09:20"]
    assert f"add puzzle\n    new: puzzle@{SUN}" in steps[f"{SUN} 09:25"] and "isn't in the record" not in str(steps)


def test_it_runs_the_way_the_readme_says(tmp_path):
    state, record = lived([(f"{SUN} 09:30", "/api/edit", {"id": f"sleep@{SUN}", "end": f"{SUN} 10:30"})])
    (tmp_path / "report.txt").write_text(json.dumps(report(state, record)))
    ran = subprocess.run([sys.executable, "tests/explain.py", tmp_path / "report.txt"], cwd=conftest.ROOT, capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
    assert f"MOVED judo@{SUN}" in ran.stdout
