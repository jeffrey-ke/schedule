"""desiderata.toml belongs to its owner: an edit in the app changes that event's lines and nothing else.

Each golden file is the diff one edit makes to tests/golden/desiderata/week.toml. After a change you meant to make:
UPDATE_GOLDEN=1 uv run pytest tests/test_desiderata_text.py, then read the diffs.
"""
import difflib
import os
import pathlib

import pytest
from fastapi.testclient import TestClient

import server
from conftest import set_clock

GOLDEN = pathlib.Path(__file__).parent / "golden" / "desiderata"
WEEK = (GOLDEN / "week.toml").read_text()
PIANO = {"name": "piano", "when": ["Thu 17:00", "Sun 11:00"], "minutes": 45, "min_minutes": 30, "slide": 60, "priority": 40,
         "fixed": False, "before": 0, "after": 15, "gap": 0, "follows": None}
DENTIST = {**PIANO, "name": "dentist", "when": ["2026-12-15 14:00"], "minutes": 60, "min_minutes": 60, "slide": 0, "after": 0,
           "priority": None, "fixed": True}


@pytest.fixture
def edit(monkeypatch, tmp_path):
    """edit(text, name, change) makes one edit to a file with this text, and returns the new text
    and how the page describes each event before and after. change: the fields that change, or None to delete. name None: add."""
    path = tmp_path / "desiderata.toml"
    for key, value in {"desiderata": path, "live": tmp_path / "live.toml", "report": []}.items():
        monkeypatch.setitem(server.S, key, value)
    set_clock("2026-12-14 00:00")
    http = TestClient(server.app)

    def edit(text, name, change):
        path.write_text(text)
        http.post("/api/reset")
        before = {w["name"]: w for w in http.get("/api/state").json()["desiderata"]}
        r = http.post("/api/desiderata", json={"name": name, "event": None if change is None else {**before.get(name, {}), **change}})
        assert r.status_code == 200, r.text
        return path.read_text(), before, {w["name"]: w for w in r.json()["desiderata"]}
    yield edit
    server.undo_stack.clear()
    server.redo_stack.clear()


def diff(old, new, a="before", b="after"):
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in difflib.unified_diff(old.splitlines(True), new.splitlines(True), a, b, n=2))


EDITS = {
    "time": ("call", {"when": ["Wed 18:30"]}),
    "one_of_two_times": ("judo", {"when": ["Mon 17:00", "Fri 16:45"]}),
    "length": ("call", {"minutes": 90, "min_minutes": 90}),
    "priority": ("judo", {"priority": 65}),
    "never_moves": ("judo", {"fixed": True, "priority": None, "slide": 0, "gap": 0, "min_minutes": 90}),
    "can_move_again": ("work", {"fixed": False, "priority": 50, "slide": 60}),
    "travel": ("work", {"before": 45, "after": 20}),
    "no_travel": ("work", {"before": 0}),
    "rename": ("judo", {"name": "climbing"}),
    "add": (None, PIANO),
    "add_one_off": (None, DENTIST),
    "add_after": (None, {**DENTIST, "name": "folding", "fixed": False, "priority": 50, "slide": 7 * 1440, "when": ["2026-12-16 19:00"], "follows": "call@2026-12-16"}),
    "delete": ("judo", None),
}


@pytest.mark.parametrize("which", EDITS)
def test_an_edit_changes_only_its_own_lines(edit, which):
    new, _, _ = edit(WEEK, *EDITS[which])
    got, golden = diff(WEEK, new), GOLDEN / f"{which}.diff"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        golden.write_text(got)
    expected = golden.read_text() if golden.exists() else ""
    if got != expected:
        pytest.fail(f"{golden.name} would change:\n" + diff(expected, got, "golden", "now"), pytrace=False)


@pytest.mark.parametrize("which", EDITS)
def test_the_new_text_says_what_was_asked(edit, which):
    name, change = EDITS[which]
    _, old, new = edit(WEEK, name, change)
    if change is None:
        del old[name]
    else:
        event = {**old.pop(name, {}), **change}
        old[event["name"]] = {**event, "once": event["when"][0][0].isdigit()}
    assert new == old


# ---- Comments in other places

ABOVE = WEEK.replace('[[event]]\nname = "call"', '# Ask first.\n[[event]]\nname = "call"')


def test_a_comment_right_above_an_event_stays_there(edit):
    new, _, _ = edit(ABOVE, "judo", {"priority": 65})
    assert new == ABOVE.replace("= 60  # keep", "= 65  # keep")


@pytest.mark.parametrize("text, name, comment", [
    (ABOVE, "judo", "# Ask first."),
    (WEEK.replace('[[event]]\nname = "call"', '# ---- People\n\n[[event]]\nname = "call"'), "judo", "# ---- People"),
    (WEEK, "call", "# The end."),
], ids=["right above the next", "a heading", "at the end"])
def test_deleting_an_event_keeps_the_comments_after_it(edit, text, name, comment):
    new, _, after = edit(text, name, None)
    assert name not in after
    assert comment in new


def test_a_comment_beside_another_of_its_times_stays(edit):
    text = WEEK.replace('"Mon 16:45",', '"Mon 16:45",  # with Sam')
    new, _, _ = edit(text, "judo", {"when": ["Mon 16:45", "Fri 17:00"]})
    assert "# with Sam" in new
