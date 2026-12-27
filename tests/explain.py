"""Reads what "Report a problem" makes on the phone (phone/report.js), and says change by change what moved and why.

    uv run python tests/explain.py "schedule report 2026-12-14.txt"

The report has the owner's schedule in it. Keep it, and what this prints, out of the repository, its issues and pull requests.

Why something moved: it plans that change again, once as it was and once with the event held where it was. Either that breaks one of
the rules (plan_rules.py), or it costs more. Needs what the tests need (README).
"""
import json
import sys
import tomllib

import conftest
from conftest import phone
from plan_rules import broken_rules, cost
from solve import clock, fmt

SLOW = 3000  # ms


def explain(report):
    yield f"{report['at']}, version {report['version']}: {report['wrong'] or '(no words with it)'}"
    yield "On screen: " + " ".join(report["screen"]["text"].split())
    for e in report["errors"]:
        yield f"ERROR in the page, {e['at']}: {e['error']}"
    for step, before, after in walked(report):
        yield from told(step, before, after)


def walked(report):
    """Each step with everything as it was before it and after it: { desiderata, simulated, entries }."""
    here = {"desiderata": report.get("desiderata") or "", "simulated": report.get("simulated"),
            "entries": {e["id"]: e for e in tomllib.loads(report.get("live") or "").get("entry", [])}}
    found = []
    for step in reversed(report["steps"]):
        changed, before = step.get("changed") or {}, dict(here)
        if "simulated" in changed:
            before["simulated"] = changed["simulated"][0]
        if "desiderata" in changed:
            at, was, now = changed["desiderata"]
            before["desiderata"] = here["desiderata"][:at] + was + here["desiderata"][at + len(now):]
        entries = {id: e for id, e in here["entries"].items() if id not in changed.get("entries", {})}
        before["entries"] = entries | {id: was for id, (was, _) in changed.get("entries", {}).items() if was}
        lost = [id for id, (_, now) in changed.get("entries", {}).items() if here["entries"].get(id) != now]
        found.append((step | {"lost": lost}, before, here))
        here = before
    return reversed(found)


def told(step, before, after):
    asked = {k: v for k, v in (step.get("body") or {}).items() if k != "files"}
    path, changed = step.get("path"), step.get("changed", {})
    did = step.get("did") or {"/api/undo": "Undo", "/api/redo": "Redo", "/api/state": "(just looking)"}.get(path, path)
    yield f"\n{step.get('at')}  {did}" + (f"  {json.dumps(asked, ensure_ascii=False)}" if asked else "")
    if "status" not in step:
        yield "    NEVER FINISHED: it was still busy, or the app was closed"
    if "said" in step:
        yield f"    REFUSED ({step['status']}): {step['said']}"
    if step.get("ms", 0) > SLOW:
        yield f"    slow: {step['ms'] / 1000:.1f} s"
    if step["lost"]:
        yield f"    a change after this one isn't in the record: {', '.join(step['lost'])}"
    why = {}
    if path in ("/api/edit", "/api/desiderata") and changed.get("entries"):
        why = reasons(step, before, after)
        if why is None:
            yield "    planning this again gives something else: it may be fixed by now"
    for id, (was, now) in changed.get("entries", {}).items():
        a, b = place(was), place(now)
        if not was:
            yield f"    new: {id} at {b}"
        elif not now:
            yield f"    gone: {id}, it was at {a}"
        elif a == b:
            yield f"    {id}: {differs(was, now)}"
        else:
            yield f"    MOVED {id}: {a} -> {b}"
            if why and id in why:
                yield f"        {why[id]}"


def reasons(step, before, after):
    """{id: why it isn't where it was} for what the planner moved, or None if it now plans this change differently."""
    desiderata, mine = tomllib.loads(after["desiderata"]), (step.get("body") or {}).get("id")
    now = before["simulated"] if before["simulated"] is not None else clock(step["at"])
    # what the planner was given: everything as it was, except for the entry the change was about
    live = [after["entries"][id] if id == mine else e for id, e in before["entries"].items() if id in after["entries"]]

    def plan(live):
        return phone("solve", desiderata=desiderata, live=live, now=now, horizon=14)["entries"]
    planned = plan(live)
    if {e["id"]: place(e) for e in planned} != {id: place(e) for id, e in after["entries"].items()}:
        return None
    found = {}
    for was in live:
        if was["id"] == mine or "start" not in was or place(was) == place(after["entries"][was["id"]]):
            continue
        try:
            held = plan([e | {"pinned": True} if e is was else e for e in live])
        except RuntimeError:  # no plan at all
            found[was["id"]] = "it couldn't stay: nothing else would fit"
            continue
        held = [was if e["id"] == was["id"] else e for e in held]
        broken = broken_rules(desiderata, live, fmt(now), held)
        found[was["id"]] = ("it couldn't stay, by this rule: " + "; ".join(broken) if broken else
                            "staying would cost {:,}, and this costs {:,}".format(*[cost(desiderata, live, fmt(now), p) for p in (held, planned)]))
    return found


def place(e):
    if not e:
        return None
    if "start" not in e:
        return "nowhere: it didn't fit"
    return f"{e['start']}–{e['end'][11:]}" + ("" if e.get("happened", True) else " (cancelled)" if e.get("cancelled") else " (didn't happen)")


def differs(a, b):
    return ", ".join(f"{k} {a.get(k)} -> {b.get(k)}" for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k))


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        for line in explain(json.load(f)):
            print(line)
    conftest.pytest_sessionfinish()
