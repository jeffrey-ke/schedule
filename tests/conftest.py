"""Runs the planner and API tests twice: on solve.py and server.py, and on the phone's JavaScript (phone/).

The tests don't know which they're testing. `solve.solve`, `solve.write`, `solve.minutes` and the server's /api go to the
one the `engine` fixture names. The phone's code gets the files' text and hands back new text, so the tests see the same files.
Needs Node, and once: npm ci --prefix phone
"""
import json
import os
import pathlib
import shutil
import subprocess

import pytest
from playwright.sync_api import Error as playwright_error
from starlette.responses import JSONResponse
from starlette.requests import Request

import server
import solve

ROOT = pathlib.Path(__file__).parent.parent
ON_BOTH = {"test_solve", "test_plan_rules", "test_operations", "test_server", "test_desiderata_text"}
python = {"solve": solve.solve, "write": solve.write, "minutes": solve.minutes, "app": server.app, "now": server.current_now}
running = {"engine": "python", "node": None}


def set_clock(text):
    """What time it is, "2026-12-14 16:00", for the server and the phone's code. The app itself can't change it."""
    server.current_now = lambda: solve.clock(text)


def phone(call, **args):
    """Ask the phone's code. It fails the way Python's does: SystemExit for no schedule, else an error."""
    node = running["node"]
    if node is None or node.poll() is not None:
        node = running["node"] = subprocess.Popen(["node", str(ROOT / "tests" / "phone.mjs")], text=True, encoding="utf-8",
                                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    node.stdin.write(json.dumps({"call": call, **args}) + "\n")
    node.stdin.flush()
    line = node.stdout.readline()
    assert line, "the phone's code stopped"
    reply = json.loads(line)
    if "error" in reply:
        raise RuntimeError(reply["stack"])
    return reply["result"]


def solve_(desiderata, live, now, horizon_days=14, log=print):
    if running["engine"] == "python":
        return python["solve"](desiderata, live, now, horizon_days, log)
    result = phone("solve", desiderata=desiderata, live=live, now=now, horizon=horizon_days)
    for line in result["lines"]:
        log(line)
    return result["entries"]


def write(entries, path, now):
    if running["engine"] == "python":
        return python["write"](entries, path, now)
    pathlib.Path(path).write_text(phone("write", entries=entries, now=now))


def minutes(value):
    return python["minutes"](value) if running["engine"] == "python" else phone("minutes", value=value)


def read(path):
    return path.read_text() if path.exists() else None


def operate(path, body):
    """One request to the phone's code, on the server's own files and history."""
    S = server.S
    files = {"desiderata": S["desiderata"], "live": S["live"], "backup": S["live"].with_suffix(".bak.toml")}
    before = {**{k: read(p) for k, p in files.items()}, "report": S["report"],
              "undo": list(server.undo_stack), "redo": list(server.redo_stack)}
    r = phone("operate", state=before, path=path, body=body, now=server.current_now())
    after = r["state"]
    for k, p in files.items():
        if after[k] != before[k]:
            p.write_text(after[k])
    S["report"] = after["report"]
    server.undo_stack[:], server.redo_stack[:] = after["undo"], after["redo"]
    return r["status"], r["body"]


async def app(scope, receive, send):
    if running["engine"] == "python" or scope["type"] != "http" or not scope["path"].startswith("/api/"):
        return await python["app"](scope, receive, send)
    text = await Request(scope, receive).body()
    status, body = operate(scope["path"], json.loads(text) if text else None)
    await JSONResponse(body, status)(scope, receive, send)


solve.solve, solve.write, solve.minutes, server.app = solve_, write, minutes, app  # before the test files import them


def pytest_generate_tests(metafunc):
    if metafunc.module.__name__ in ON_BOTH:
        metafunc.parametrize("engine", ["python", "phone"], indirect=True)


@pytest.fixture(autouse=True)
def engine(request, monkeypatch):
    running["engine"] = getattr(request, "param", "python")
    if running["engine"] == "phone":
        needs_phone()
        monkeypatch.delenv("UPDATE_GOLDEN", raising=False)  # the phone is held to what Python recorded
    yield running["engine"]
    running["engine"] = "python"
    server.current_now = python["now"]


def needs_phone():
    if not shutil.which("node") or not (ROOT / "phone" / "node_modules").exists():
        cannot_run("the phone's code needs Node and `npm ci --prefix phone`")


def cannot_run(why):
    """Skip a test on the owner's computer. Where nobody would notice (GitHub, a cloud session), it fails."""
    away = os.environ.get("CI") or os.environ.get("CLAUDE_CODE_REMOTE")
    (pytest.fail if away else pytest.skip)(why)


def start_browser(playwright, engine="chrome"):
    """Chrome, from CHROME_PATH if it isn't in its usual place, or the engine of the iPhone's Safari."""
    try:
        if engine == "webkit":
            return playwright.webkit.launch()
        path = os.environ.get("CHROME_PATH")
        return playwright.chromium.launch(**({"executable_path": path} if path else {"channel": "chrome"}))
    except playwright_error as e:
        cannot_run(f"The browser can't start: {str(e).splitlines()[0]}")


def pytest_sessionfinish():
    if running["node"]:
        running["node"].stdin.close()
        running["node"].wait(5)


@pytest.fixture(scope="session")
def playwright():
    """What starts the browsers. A process can hold only one, and may be given tests of several files."""
    with pytest.importorskip("playwright.sync_api").sync_playwright() as p:
        yield p
