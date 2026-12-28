"""The phone's pages: every test in test_browser.py again, on the built files (phone/build.mjs) with nothing behind them but
a server of plain files. Then what only the phone does: keeping the schedule itself, starting out, copies.

BROWSER=webkit runs them in the engine of the iPhone's Safari (uv run playwright install webkit).
"""
import functools
import http.server
import json
import os
import shutil
import subprocess
import threading
import tomllib
import urllib.parse

import conftest
import explain
import test_browser
from solve import clock
from test_browser import *  # noqa: F403  the tests themselves
from test_browser import DAYS, MON, TUE, WEEK, App, expect, pytest, sync_api

GATE = """() => { const answer = window.fetch;  // the tests hold and watch requests: let each pass by the file server first
  window.fetch = async (path, options) => { if (String(path).startsWith('/api/')) await phone.network(path, options); return answer(path, options); } }"""
PLANS = {}


class Files(http.server.SimpleHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"] or 0))
        self.do_GET()

    def do_GET(self):
        if self.path.startswith("/api/"):  # only GATE asks for these, and ignores what it gets
            self.send_response(200)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        super().do_GET()

    def log_message(self, *_):
        pass


class Web(http.server.ThreadingHTTPServer):
    request_queue_size = 64  # a page asks for all its files at once; the usual 5 can turn one away


def build(folder, source=conftest.ROOT):
    conftest.needs_phone()
    subprocess.run(["node", str(source / "phone" / "build.mjs"), str(folder)], check=True)


def serve(folder):
    web = Web(("127.0.0.1", 0), functools.partial(Files, directory=str(folder)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    return web


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone")
    build(folder)
    web = serve(folder)
    yield type("Server", (), {"url": f"http://127.0.0.1:{web.server_port}", "folder": folder})
    web.shutdown()


@pytest.fixture(scope="session")
def chrome(playwright):
    browser = conftest.start_browser(playwright, os.environ.get("BROWSER", "chrome"))
    yield browser
    browser.close()


@pytest.fixture
def context(chrome, monkeypatch):
    monkeypatch.delenv("UPDATE_GOLDEN", raising=False)  # the phone is held to what the server's pages said
    context = chrome.new_context(viewport={"width": 1400, "height": 1300}, locale="en-US", timezone_id="America/New_York",
                                 reduced_motion="reduce", accept_downloads=True, service_workers="block")  # they'd hide requests from the tests
    context.set_default_timeout(4000)
    context.route(test_browser.re.compile(r"^https?://(?!127\.0\.0\.1:)"), lambda route: pytest.fail(f"it asked the internet for {route.request.url}"))
    yield context
    context.close()


@pytest.fixture
def app(server, context):
    app = PhoneApp(server, context.new_page())
    yield app
    assert not app.errors


def planned(toml):
    """The plan from Monday morning, as the server's tests start with."""
    if toml not in PLANS:
        state = {"desiderata": toml, "live": None, "backup": None, "report": [], "undo": [], "redo": []}
        PLANS[toml] = conftest.phone("operate", state=state, path="/api/reset", body={}, now=clock(f"{MON} 00:00"))["state"]["live"]
    return PLANS[toml]


class PhoneApp(App):
    def ask(self, path, body=None):
        r = self.page.evaluate("([path, body]) => phone.ask(path, body)", [path, body])
        assert r["status"] == 200, r
        return r["body"]

    def state(self):
        return self.ask("/api/state")

    def open(self, path="/", toml=WEEK, now=f"{MON} 16:00"):
        self.first(now)
        self.ask("/api/open", {"files": [toml, planned(toml)]})
        self.goto(path)
        return self.page

    def wait_until(self, now):
        self.page.clock.set_fixed_time(now.replace(" ", "T") + ":00-05:00")
        self.come_back()

    def first(self, now=f"{MON} 08:00"):
        """The first time the phone opens it: there's nothing yet."""
        self.page.clock.set_fixed_time(now.replace(" ", "T") + ":00-05:00")
        self.page.goto(self.server.url + "/index.html")
        expect(self.page.get_by_role("dialog")).to_be_visible()

    def goto(self, path):
        self.page.goto(self.server.url + {"/": "/index.html", "/desiderata": "/desiderata.html"}[path])
        self.page.wait_for_selector(".fc-event")
        self.settle()
        self.page.evaluate(GATE)


# ---- The two that differ: the menu has more things in it, and the other page has another address

def test_the_page_stays_quiet_until_you_ask(app):
    page = app.open()
    assert app.buttons("#bar") == ["Undo", "+", "⋯"]
    page.get_by_role("button", name="More", exact=True).click()
    assert app.buttons("#menu") == ["Redo", "Priorities", "Start over", "Send to Calendar", "Save a copy", "Open a copy", "Report a problem"]


def pin(app):
    """The quickest change there is."""
    app.event("judo", "Mon").click()
    app.click("Pin")


def test_what_moved_into_the_menu_still_works(app):
    app.open()
    pin(app)
    app.undo()
    app.saves(lambda: app.pick("Redo"))
    assert app.entry("judo", MON)["pinned"]
    app.saves(lambda: app.pick("Start over"))
    app.pick("Desiderata")
    app.page.wait_for_selector(".fc-event")
    app.page.get_by_role("link", name="Schedule").click()
    app.page.wait_for_selector(".fc-event.current")


# ---- It keeps the schedule itself

def test_everything_is_still_there_after_closing_it(app, context):
    app.open()
    app.drag_edge("bottom", "Mon", "16:30", "16:45")
    app.choose("Lengthen")
    pin(app)
    before = app.state()
    app.page.close()
    app.page = context.new_page()
    app.page.clock.set_fixed_time(f"{MON}T16:00:00-05:00")
    app.goto("/")
    assert app.state() == before
    app.undo()
    app.undo()  # the history too
    assert app.span("work", MON) == (f"{MON} 08:00", f"{MON} 16:30")


OLD = """({ simulated }) => new Promise((done, failed) => {  // idb-keyval's own database
    const open = indexedDB.open('keyval-store');
    open.onerror = failed;
    open.onsuccess = () => { const kept = open.result.transaction('keyval', 'readwrite').objectStore('keyval'), got = kept.get('state');
        got.onsuccess = () => { kept.put({ ...got.result, simulated }, 'state').onsuccess = () => { open.result.close(); done(); }; }; }; })"""


def test_a_schedule_saved_while_it_didnt_follow_the_clock_does_now(app):
    """Until December 2026 you could stop the clock at an event, and that was saved too."""
    app.open()
    app.page.evaluate(OLD, {"simulated": clock(f"{MON} 12:00")})
    app.goto("/")
    assert app.state()["now"] == f"{MON} 16:00"
    pin(app)
    app.undo()
    assert app.state()["now"] == f"{MON} 16:00"


def test_two_tabs_take_turns(app, context):
    app.open()
    other = context.new_page()
    other.goto(app.server.url + "/index.html")
    other.wait_for_selector(".fc-event")
    ask = "id => phone.ask('/api/edit', { id, cancelled: true }).then(r => r.status)"
    for page, name in [(app.page, "judo"), (other, "call")]:
        page.evaluate(f"window.sent = ({ask})('{name}@{MON}')")
    assert [page.evaluate("window.sent") for page in (app.page, other)] == [200, 200]
    assert not app.entry("judo", MON)["happened"] and not app.entry("call", MON)["happened"]


def test_a_change_that_cant_be_saved_isnt_made_and_says_so(app):
    app.open()
    before = app.state()
    full = "IDBObjectStore.prototype.put = () => { throw new DOMException('no room', 'QuotaExceededError'); };\n"
    app.page.route("**/worker.js", lambda route: route.fulfill(body=full + (app.server.folder / "worker.js").read_text(), content_type="text/javascript"))
    app.goto("/")
    app.event("judo", "Mon").click()
    app.page.get_by_role("button", name="Pin", exact=True).click()
    expect(app.page.locator("#message")).to_contain_text("couldn't be saved")
    assert app.state() == before


def test_only_the_last_hundred_steps_can_be_undone(app):
    """The history is saved with every change, so it can't grow forever."""
    app.open()
    app.page.evaluate("""async () => { for (let i = 0; i < 105; i++)
        await phone.ask('/api/edit', { id: 'judo@2026-12-14', pinned: i % 2 === 0 }); }""")
    undone = app.page.evaluate("async () => { let n = 0; while ((await phone.ask('/api/undo', {})).status === 200) n++; return n; }")
    assert undone == 100


# ---- Starting out

def test_the_first_time_it_offers_an_example(app):
    app.first()
    app.page.get_by_role("button", name="Try an example week").click()
    app.page.wait_for_selector(".fc-event.current")
    assert app.page.get_by_role("dialog").count() == 0
    s = app.state()
    assert s["undo"] is None and s["now"] == f"{MON} 08:00"
    assert all("start" in e for e in s["entries"])  # it all fits


def choose_files(app, button, *files):
    with app.page.expect_file_chooser() as chooser:
        button()
    chooser.value.set_files([{"name": name, "mimeType": "text/plain", "buffer": text.encode()} for name, text in files])


def test_the_first_time_you_can_open_your_own_files(app):
    app.first()
    mine = app.page.get_by_role("button", name="Open my files").click
    choose_files(app, mine, ("notes.txt", "buy milk"))
    expect(app.page.get_by_role("dialog")).to_contain_text("notes.txt")
    choose_files(app, mine, ("desiderata.toml", WEEK))
    app.page.wait_for_selector(".fc-event.current")
    assert app.span("judo", MON) == (f"{MON} 16:45", f"{MON} 18:15")


def test_the_file_picker_is_part_of_the_page_while_its_open(app):
    """An iPhone can forget one that isn't, and then what you pick goes nowhere."""
    app.first()
    with app.page.expect_file_chooser() as chooser:
        app.page.get_by_role("button", name="Open my files").click()
    assert chooser.value.element.evaluate("e => e.isConnected")
    chooser.value.set_files([{"name": "desiderata.toml", "mimeType": "text/plain", "buffer": WEEK.encode()}])
    app.page.wait_for_selector(".fc-event.current")
    assert app.page.locator("input[type=file]").count() == 0


def test_the_first_time_it_says_its_opening_your_files_until_theyre_open(app):
    app.first()
    app.page.evaluate("""() => { const send = Worker.prototype.postMessage;  // a slow planner
        Worker.prototype.postMessage = function (m) { Worker.prototype.postMessage = send; window.go = () => this.postMessage(m); }; }""")
    choose_files(app, app.page.get_by_role("button", name="Open my files").click, ("desiderata.toml", WEEK))
    expect(app.page.get_by_role("dialog")).to_contain_text("Opening your files…")
    expect(app.page.get_by_role("button", name="Open my files")).to_be_disabled()
    app.page.wait_for_function("!!window.go")
    app.page.evaluate("go()")
    app.page.wait_for_selector(".fc-event.current")


UNREADABLE = """() => { const text = File.prototype.text; File.prototype.text = function () {
    return this.name.startsWith('live') ? Promise.reject(new DOMException('The I/O read operation failed.')) : text.call(this); }; }"""


def test_a_file_that_cant_be_read_is_named_wherever_you_open_it(app):
    app.first()
    app.page.evaluate(UNREADABLE)
    files = ("desiderata.toml", WEEK), ("live.toml", "")
    mine = app.page.get_by_role("button", name="Open my files")
    choose_files(app, mine.click, *files)
    expect(app.page.get_by_role("dialog")).to_contain_text("live.toml couldn't be read")
    choose_files(app, mine.click, files[0])  # and you can try again
    app.page.wait_for_selector(".fc-event.current")
    choose_files(app, lambda: app.pick("Open a copy"), *files)
    expect(app.page.locator("#message")).to_contain_text("live.toml couldn't be read")


# ---- Copies

def test_a_copy_opened_on_another_phone_is_the_same_schedule(app, server, chrome):
    app.open()
    app.drag_edge("bottom", "Mon", "16:30", "17:30")
    app.choose("Lengthen")
    app.page.evaluate("""() => { navigator.canShare = () => true;
        navigator.share = async ({ files }) => { window.shared = await Promise.all(files.map(async f => [f.name, await f.text()])); } }""")
    app.pick("Save a copy")
    app.page.wait_for_function("window.shared")
    files = app.page.evaluate("window.shared")
    assert [name for name, _ in files] == [f"desiderata {MON}.toml", f"live {MON}.toml"]
    assert files[0][1] == WEEK and tomllib.loads(files[1][1])["entry"]
    other = chrome.new_context(timezone_id="America/New_York", locale="en-US", service_workers="block")
    try:
        phone = PhoneApp(server, other.new_page())
        phone.first(f"{MON} 16:00")
        choose_files(phone, phone.page.get_by_role("button", name="Open my files").click, *files)
        phone.page.wait_for_selector(".fc-event.current")
        assert phone.state()["entries"] == app.state()["entries"]
    finally:
        other.close()


def test_where_it_cant_share_a_copy_is_downloaded(app):
    app.open()
    app.page.evaluate("navigator.canShare = undefined")
    got = []
    app.page.on("download", lambda d: got.append(d.suggested_filename))
    app.pick("Save a copy")
    for _ in range(40):
        if len(got) == 2:
            break
        app.page.wait_for_timeout(50)
    assert sorted(name.replace("_", " ") for name in got) == [f"desiderata {MON}.toml", f"live {MON}.toml"]  # WebKit on Linux says _


def test_opening_a_copy_can_be_undone(app):
    app.open()
    before = app.state()
    news = '[[event]]\nname = "news"\nwhen = ["daily 12:00"]\nminutes = "1h"\nfixed = true\n'
    app.saves(lambda: choose_files(app, lambda: app.pick("Open a copy"), ("news.toml", news)))
    assert app.want("news") and not app.want("judo")
    app.undo()
    assert app.state()["entries"] == before["entries"] and app.want("judo")


def test_a_copy_chosen_during_a_refresh_is_opened_after_it(app):
    """Coming back from the file picker can refresh the page."""
    app.open()
    news = '[[event]]\nname = "news"\nwhen = ["daily 12:00"]\nminutes = "1h"\nfixed = true\n'
    with app.page.expect_file_chooser() as chooser:
        app.pick("Open a copy")
    held = []
    app.page.route("**/api/state", held.append)
    with app.page.expect_request("**/api/state"):
        app.page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    chooser.value.set_files([{"name": "news.toml", "mimeType": "text/plain", "buffer": news.encode()}])
    app.page.wait_for_timeout(200)
    held[0].continue_()
    expect(app.page.locator("#message")).to_have_text("Opened your copy.")
    assert app.want("news")


def test_a_phone_sized_screen_can_open_it(app):
    app.page.set_viewport_size({"width": 390, "height": 844})
    app.first()
    box = app.page.get_by_role("dialog").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390


# ---- The iPhone's Calendar

def sent(app):
    """Send to Calendar -> what its link hands to the Shortcut: the days it's about, and [start, end, name] of each event."""
    app.pick("Send to Calendar")
    link = urllib.parse.urlsplit(app.page.get_by_role("link", name="Send", exact=True).get_attribute("href"))
    assert (link.scheme, link.netloc) == ("shortcuts", "run-shortcut")
    asked = dict(urllib.parse.parse_qsl(link.query, strict_parsing=True))
    assert asked["name"] == "Send-Schedule" and asked["input"] == "text" and "+" not in link.query  # Shortcuts takes a + as it is
    days, *events = [line.split("@") for line in asked["text"].split("\n")]
    app.page.get_by_role("dialog").get_by_role("button", name="Close").click()
    return days, events


def test_what_goes_to_the_calendar_is_what_happens_from_today_on(app):
    app.open(now=f"{TUE} 08:00")
    entries = [e for e in app.state()["entries"] if e.get("start") and e["happened"]]
    assert any(e["start"] < TUE for e in entries)
    days, events = sent(app)
    assert days == [f"{TUE} 00:00", "2027-12-15 00:00"]
    assert events == sorted([e["start"], e["end"], e["name"]] for e in entries if e["start"] >= TUE)
    assert len({start[:10] for start, _, _ in events}) >= 14


def test_what_doesnt_happen_isnt_sent(app):
    app.open(now=f"{MON} 08:00")
    before = sent(app)[1]
    app.ask("/api/edit", {"id": f"judo@{MON}", "happened": False, "cancelled": True})
    assert [e for e in before if e not in sent(app)[1]] == [e for e in before if e[2] == "judo" and e[0] < TUE] != []


def test_the_first_time_it_says_how_to_set_it_up_and_later_keeps_that_folded(app):
    page = app.open()
    app.pick("Send to Calendar")
    get = page.get_by_role("button", name="Get the Shortcut")
    expect(get).to_be_visible()
    send = page.get_by_role("link", name="Send", exact=True)
    page.set_viewport_size({"width": 390, "height": 844})
    assert send.bounding_box()["height"] >= 44
    send.evaluate("a => a.addEventListener('click', e => e.preventDefault())")  # there's no Shortcuts app here
    send.click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    app.pick("Send to Calendar")
    expect(send).to_be_visible()
    expect(get).to_be_hidden()
    page.get_by_text("Set it up").click()
    expect(get).to_be_visible()


def test_the_shortcut_goes_through_the_share_sheet(app):
    """A link to it shows the file as text in an app on the Home Screen."""
    page = app.open()
    page.evaluate("""() => { navigator.canShare = () => true; navigator.share = async ({ files: [file] }) => {
        window.shared = [file.name, new TextDecoder().decode((await file.arrayBuffer()).slice(0, 4))]; } }""")
    app.pick("Send to Calendar")
    get = page.get_by_role("button", name="Get the Shortcut")
    get.click()
    page.wait_for_function("!!window.shared")
    assert page.evaluate("window.shared") == ["Send-Schedule.shortcut", "AEA1"]  # signed: iPhones refuse any other
    page.evaluate("() => { navigator.share = async () => { throw new Error('no room'); } }")
    get.click()
    expect(page.get_by_role("dialog")).to_contain_text("That didn't work: no room")


# ---- What happened, for when something goes wrong

def report(app, wrong=""):
    """Report a problem -> what's in the file it shares."""
    app.page.evaluate("""() => { navigator.canShare = () => true;
        navigator.share = async ({ files: [file] }) => { window.shared = [file.name, await file.text()]; } }""")
    app.pick("Report a problem")
    dialog = app.page.get_by_role("dialog")
    dialog.get_by_role("textbox").fill(wrong)
    dialog.get_by_role("button", name="Share").click()
    app.page.wait_for_function("!!window.shared")
    name, text = app.page.evaluate("window.shared")
    assert name == f"schedule report {MON}.txt"
    dialog.get_by_role("button", name="Close").click()
    return json.loads(text)


def test_a_report_says_what_was_done_and_what_it_changed(app):
    app.open()
    app.drag_edge("bottom", "Mon", "16:30", "17:30")
    app.choose("Lengthen")
    refused = app.page.evaluate("id => phone.ask('/api/edit', { id, start: '2026-12-13 09:00' })", f"call@{WED}")
    app.state()  # looking changes nothing
    r = report(app, "judo moved")
    assert r["wrong"] == "judo moved" and r["at"] == f"{MON} 16:00"
    assert r["desiderata"] == WEEK and tomllib.loads(r["live"])["entry"]
    assert "judo" in r["screen"]["text"]
    longer, last = r["steps"][-2:]
    assert (longer["path"], longer["body"]["id"], longer["did"], longer["status"]) == ("/api/edit", f"work@{MON}", "work +60 min", 200)
    was, now = longer["changed"]["entries"][f"judo@{MON}"]
    assert (was["start"], now["start"]) == (f"{MON} 16:45", app.entry("judo", MON)["start"])
    assert last["status"] == refused["status"] == 400 and last["said"] == refused["body"]["detail"] and not last["changed"]
    read = "\n".join(explain.explain(r))
    assert f"MOVED judo@{MON}: {MON} 16:45" in read and "REFUSED (400)" in read and "gives something else" not in read


def test_a_report_leads_back_from_the_schedule_as_it_is_now(app):
    """So whoever reads it can work out how everything was before each change."""
    app.open()
    before = app.ask("/api/files")
    pin(app)
    judo = next(e for e in app.state()["desiderata"] if e["name"] == "judo")
    event = {k: v for k, v in judo.items() if k != "once"}
    app.ask("/api/desiderata", {"name": "judo", "event": {**event, "priority": 12}})
    app.undo()
    app.saves(lambda: app.pick("Redo"))
    r = report(app)
    assert [s["path"] for s in r["steps"][-4:]] == ["/api/edit", "/api/desiderata", "/api/undo", "/api/redo"]
    entries, text = {e["id"]: e for e in tomllib.loads(r["live"])["entry"]}, r["desiderata"]
    for step in reversed(r["steps"][-4:]):
        for id, (was, now) in step["changed"].get("entries", {}).items():
            assert entries.pop(id, None) == now
            if was:
                entries[id] = was
        if "desiderata" in step["changed"]:
            at, was, now = step["changed"]["desiderata"]
            assert text[at:at + len(now)] == now
            text = text[:at] + was + text[at + len(now):]
    assert text == before["desiderata"] and entries == {e["id"]: e for e in tomllib.loads(before["live"])["entry"]}


def test_what_never_finished_is_in_the_report(app):
    app.open()
    app.page.route("**/cpsat.wasm", lambda route: None)  # the planner never comes
    app.page.goto(app.server.url + "/index.html")
    r = report(app)
    assert r["steps"][-1]["path"] == "/api/state" and "status" not in r["steps"][-1]


def test_errors_in_the_page_are_in_the_report_even_after_closing_it(app):
    app.open()
    pin(app)
    app.page.evaluate("() => { Promise.reject(new Error('a stray one')); }")
    app.page.evaluate("() => { render = () => { throw new Error('cannot draw it'); }; }")
    app.page.get_by_role("button", name="Undo", exact=True).click()
    expect(app.page.locator("#message")).to_have_text("cannot draw it")
    app.page.wait_for_function("localStorage.problems.includes('cannot draw it')")
    assert len(app.errors) == 2
    app.errors.clear()
    app.goto("/")
    errors = report(app)["errors"]
    assert ["a stray one" in errors[0]["error"], "cannot draw it" in errors[1]["error"]] == [True, True] and errors[0]["at"] == f"{MON} 16:00"


def test_it_remembers_a_hundred_changes_and_those_from_before_it_did(app):
    app.open()
    pin(app)
    app.page.evaluate("""() => new Promise(done => { const open = indexedDB.open("keyval-store"); open.onsuccess = () => {
        const change = open.result.transaction("keyval", "readwrite"); change.objectStore("keyval").delete("log"); change.oncomplete = done; }; })""")
    app.page.evaluate("phone.ask('/api/edit', { id: 'judo@2026-12-14', cancelled: true })")
    steps = report(app)["steps"]
    assert steps[-2]["did"] == "pin judo" and steps[-2]["changed"]["entries"]
    assert steps[-1]["path"] == "/api/edit"
    app.page.evaluate("""async () => { for (let i = 0; i < 105; i++)
        await phone.ask('/api/edit', { id: 'judo@2026-12-14', pinned: i % 2 === 0 }); }""")
    app.page.evaluate("window.shared = null")
    assert len(report(app)["steps"]) == 100


def test_a_report_can_be_copied_instead_and_says_who_its_for(app):
    app.open()
    app.page.evaluate("Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => { window.copied = text; } } })")
    app.pick("Report a problem")
    dialog = app.page.get_by_role("dialog")
    expect(dialog).to_contain_text("never")
    assert app.page.evaluate("document.activeElement.tagName") != "TEXTAREA"  # it doesn't bring up the keyboard
    dialog.get_by_role("button", name="Copy").click()
    expect(dialog).to_contain_text("Copied")
    assert json.loads(app.page.evaluate("window.copied"))["steps"]


# ---- Without a signal, and new versions

class Site:
    """The app as it's published: a folder that a new version can replace, on a server that can go away."""
    def __init__(self, folder, published, context):
        self.folder, self.context = folder, context
        shutil.copytree(published, folder / "site")
        self.web = serve(folder / "site")
        self.url = f"http://127.0.0.1:{self.web.server_port}/"

    def new_version(self):
        """Built from the same sources, except that Undo is called Take back."""
        source, built = self.folder / "source", self.folder / "built"
        shutil.copytree(conftest.ROOT / "static", source / "static")
        shutil.copytree(conftest.ROOT / "phone", source / "phone", ignore=shutil.ignore_patterns("node_modules", "dist"))
        (source / "phone" / "node_modules").symlink_to(conftest.ROOT / "phone" / "node_modules")
        page = source / "static" / "index.html"
        page.write_text(page.read_text().replace(">Undo</button>", ">Take back</button>"))
        build(built, source)
        return built

    def publish(self, built, *names):
        for name in names or os.listdir(built):
            shutil.copy(built / name, self.folder / "site" / name)

    def gone(self):
        self.web.shutdown()
        self.web.server_close()

    def open(self):
        """Open the app, as the only window of it."""
        for page in self.context.pages:
            page.close()
        page = self.context.new_page()
        page.goto(self.url)
        page.wait_for_function("document.querySelector('.fc-event, #welcome')")
        return page

    def settled(self, page):
        """Wait until a new version, if there's one, has been fetched or given up on."""
        page.evaluate("""async () => {
            const until = async done => { for (let i = 0; !await done(); i++) {
                if (i > 200) throw new Error("the app wasn't kept"); await new Promise(next => setTimeout(next, 25)); } };
            let kept;
            await until(async () => (kept = await navigator.serviceWorker.getRegistration())?.active);
            await kept.update();
            await until(() => !kept.installing); }""")

    def undo(self, page):
        return page.inner_text("#undo")


@pytest.fixture
def site(server, chrome, tmp_path):
    context = chrome.new_context(locale="en-US")
    context.set_default_timeout(6000)
    site = Site(tmp_path, server.folder, context)
    page = site.open()
    page.get_by_role("button", name="Try an example week").click()
    page.wait_for_selector(".fc-event.current")
    site.settled(page)
    yield site
    context.close()
    site.gone()


def test_it_opens_and_plans_without_a_signal(site):
    site.gone()
    page = site.open()
    page.wait_for_selector(".fc-event.current")
    asked = page.evaluate("""async () => { const next = state.entries.find(e => e.start > state.now && !e.fixed);
        return (await phone.ask('/api/edit', { id: next.id, happened: false })).status; }""")
    assert asked == 200  # which takes the planner
    page.get_by_role("button", name="More", exact=True).click()
    page.get_by_role("link", name="Desiderata").click()
    page.get_by_role("link", name="Schedule").click()
    page.wait_for_selector(".fc-event.current")


def test_a_new_version_waits_until_the_next_time_its_opened(site):
    site.publish(site.new_version())
    page = site.open()
    site.settled(page)
    page.reload()
    page.wait_for_selector(".fc-event.current")
    assert site.undo(page) == "Undo"  # not while it's open
    page = site.open()
    page.wait_for_selector(".fc-event.current")  # and the schedule is still there
    assert site.undo(page) == "Take back"
    assert len(page.evaluate("caches.keys()")) == 1
    site.gone()
    assert site.undo(site.open()) == "Take back"


def test_half_a_new_version_is_never_used(site):
    new = site.new_version()
    site.publish(new, "offline.js")  # what it needs isn't there yet
    site.settled(site.open())
    assert site.undo(site.open()) == "Undo"
    site.publish(new)
    site.settled(site.open())
    assert site.undo(site.open()) == "Take back"


# ---- The Home Screen

def test_on_the_home_screen_it_has_a_name_and_an_icon(app):
    page = app.open()
    for path in ["/", "/desiderata"]:
        app.goto(path)
        manifest = page.evaluate("fetch(document.querySelector('link[rel=manifest]').href).then(r => r.json())")
        assert manifest["name"] == "Schedule" and manifest["display"] == "standalone"
        sizes = page.evaluate("""async icons => Promise.all(icons.map(async src => {
            const image = await createImageBitmap(await (await fetch(src)).blob()); return `${image.width}x${image.height}`; }))""",
                              [i["src"] for i in manifest["icons"]] + [page.get_attribute("link[rel=apple-touch-icon]", "href")])
        assert sizes == [i["sizes"] for i in manifest["icons"]] + ["180x180"]
        assert page.get_attribute("meta[name=apple-mobile-web-app-title]", "content") == "Schedule"
