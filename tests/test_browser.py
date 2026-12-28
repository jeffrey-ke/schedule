"""Both pages, used the way a person uses them: real server, real Chrome, frozen clock, no network.

Checked by what gets saved (/api/state) and what the page says. Everything that knows how the pages are
built (selectors, "is it still re-planning?") is in the helpers at the top.
"""
import difflib
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from playwright import sync_api

import conftest
from solve import clock as minutes_at, fmt

expect = sync_api.expect

TESTS = pathlib.Path(__file__).parent
WEEK = (TESTS / "fixtures" / "option-a.toml").read_text()
FULLCALENDAR = TESTS / "fixtures" / "fullcalendar-6.1.22.min.js"
GOLDEN = TESTS / "golden" / "browser"
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MON, TUE, WED, THU = "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"
GRAB = 17  # minutes into an event: just past the middle of a half hour, where a drag lands exactly (see the last test)
DENTIST = '\n[[event]]\nname = "dentist"\nwhen = ["2026-12-17 17:00"]\nminutes = "30m"\nfixed = true\n'


# ---- The server and the browser: one of each. A test starts by putting its own files in place.

@pytest.fixture(scope="session")
def server(tmp_path_factory):
    folder = tmp_path_factory.mktemp("browser")
    desiderata, live = folder / "desiderata.toml", folder / "live.toml"
    desiderata.write_text(WEEK)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with open(folder / "server.log", "w") as log:
        process = subprocess.Popen([sys.executable, str(TESTS / "clocked_server.py"), "--port", str(port),
                                    "--desiderata", str(desiderata), "--live", str(live)], stdout=log, stderr=log)
    url, plans = f"http://127.0.0.1:{port}", {}

    def call(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with urllib.request.urlopen(urllib.request.Request(url + path, data, {"Content-Type": "application/json"}), timeout=20) as r:
            return json.load(r)

    def start(toml, now):
        desiderata.write_text(toml)
        if toml in plans:
            live.write_text(plans[toml])
        else:
            live.unlink(missing_ok=True)
            call("/clock", {"now": f"{MON} 00:00"})
            call("/api/reset", {})
            plans[toml] = live.read_text()
        call("/clock", {"now": now})

    for _ in range(200):
        try:
            call("/api/state")
            break
        except OSError:
            assert process.poll() is None, (folder / "server.log").read_text()
            time.sleep(0.1)
    yield type("Server", (), {"url": url, "call": staticmethod(call), "start": staticmethod(start)})
    process.terminate()
    process.wait()


@pytest.fixture(scope="session")
def chrome(playwright):
    browser = conftest.start_browser(playwright)
    yield browser
    browser.close()


@pytest.fixture
def app(server, chrome):
    context = chrome.new_context(viewport={"width": 1400, "height": 1300}, locale="en-US",  # tall: a whole day without scrolling
                                 timezone_id="America/New_York", reduced_motion="reduce")
    context.set_default_timeout(4000)
    context.route(re.compile(r"^https?://(?!127\.0\.0\.1:)"), lambda route: route.fulfill(path=FULLCALENDAR, content_type="text/javascript")
                  if "fullcalendar" in route.request.url else route.abort())
    app = App(server, context.new_page())
    yield app
    context.close()
    assert not app.errors


class App:
    def __init__(self, server, page):
        self.server, self.page, self.errors = server, page, []
        page.on("pageerror", lambda e: self.errors.append(str(e)))

    def open(self, path="/", toml=WEEK, now=f"{MON} 16:00"):
        self.server.start(toml, now)
        self.page.clock.set_fixed_time(now.replace(" ", "T") + ":00-05:00")
        self.goto(path)
        return self.page

    def wait_until(self, now):
        """Time passes, and you look at the page again."""
        self.server.call("/clock", {"now": now})
        self.page.clock.set_fixed_time(now.replace(" ", "T") + ":00-05:00")
        self.come_back()

    def goto(self, path):
        self.page.goto(self.server.url + path)
        self.page.wait_for_selector(".fc-event")
        self.settle()

    # What's saved
    def state(self):
        return self.server.call("/api/state")

    def entry(self, name, date):
        return next(e for e in self.state()["entries"] if e["id"] == f"{name}@{date}")

    def span(self, name, date):
        e = self.entry(name, date)
        return e["start"], e["end"]

    def want(self, name):
        return next((w for w in self.state()["desiderata"] if w["name"] == name), None)

    # What's shown
    def settle(self):
        self.page.wait_for_function("!document.body.classList.contains('busy')")

    def said(self):
        return self.page.inner_text("#message")

    def bar(self):
        """The current event, in the top bar: "work Mon 8am – 4:30pm Current"."""
        return " ".join(self.page.inner_text("#target").split())

    def buttons(self, where):
        """The buttons you can see in "#bar", "#ops" (the box over the clicked event) or "#menu" (behind ⋯)."""
        return [b.inner_text() for b in self.page.locator(f"{where} button").all() if b.is_visible()]

    def sentence(self):
        return re.sub(r"\s*\n\s*", "\n", self.page.inner_text("#sentence")).strip()

    def event(self, name, day):
        """An event on the calendar, on either page, by its name and column."""
        title = self.page.locator(".fc-event-title", has_text=re.compile(f"^{re.escape(name)}$"))
        return self.page.locator(".fc-timegrid-col[data-date]").nth(DAYS.index(day)).locator(".fc-timegrid-event").filter(has=title)

    def drawn(self, name):
        return [d for d in DAYS if self.event(name, d).count()]

    def pins(self, name):
        """The days on which it shows a pin."""
        return [d for d in DAYS if self.event(name, d).count() and any(self.event(name, d).evaluate_all(
            "es => es.map(e => getComputedStyle(e, '::after').content.includes('📌'))"))]

    def color(self, where):
        """The color of an event on the calendar, or of anything else on the page."""
        return where.first.evaluate("e => getComputedStyle(e).backgroundColor")

    def colors(self):
        """Each name on the calendar, with all the colors it has there."""
        found = {}
        for name, color in self.page.locator(".fc-timegrid-event").evaluate_all(
                "es => es.map(e => [e.querySelector('.fc-event-title').textContent, getComputedStyle(e).backgroundColor])"):
            found.setdefault(name, set()).add(color)
        return found

    def outlined(self):
        """The events on the calendar that stand out: the current one, or the ones that clash."""
        return self.page.evaluate("""() => [...document.querySelectorAll('.fc-timegrid-event')].filter(e =>
            getComputedStyle(e).outlineStyle !== 'none').map(e => e.querySelector('.fc-event-title').textContent)""")

    # What a person does
    def saves(self, action):
        """Do something that changes the schedule, and wait until it's done and drawn."""
        with self.page.expect_response(lambda r: r.request.method == "POST" and not r.url.endswith("/api/preview")):
            action()
        self.settle()

    def click(self, name):
        self.saves(self.page.get_by_role("button", name=name, exact=True).click)

    def pick(self, name):
        """Click something in the ⋯ menu."""
        self.page.get_by_role("button", name="More", exact=True).click()
        self.page.locator("#menu").get_by_text(name, exact=True).click()

    def landing(self):
        """What the card says adding the event would do, once that's worked out."""
        expect(self.page.locator("#landing")).to_have_text(re.compile("^(?!Working out).+"))
        return self.page.inner_text("#landing")

    def undo(self):
        self.click("Undo")

    def at(self, day, clock):
        """Where a time is on screen. A column runs from 6am to 6am."""
        h, m = map(int, clock.split(":"))
        column = self.page.locator(".fc-timegrid-col[data-date]").nth(DAYS.index(day)).bounding_box()
        row = self.page.locator('.fc-timegrid-slot-lane[data-time="06:00:00"]').bounding_box()
        return column["x"] + column["width"] / 2, row["y"] + row["height"] * ((h - 6) % 24 + m / 60) * 2

    def drag(self, start, end, grab=0, nudge=0):
        """From one (day, time) to another, holding it this many minutes below that, or this many pixels."""
        (x, y), (to_x, to_y), mouse = self.at(*start), self.at(*end), self.page.mouse
        nudge += grab * (self.at("Mon", "07:00")[1] - self.at("Mon", "06:00")[1]) / 60
        mouse.move(x, y + nudge)
        mouse.down()
        mouse.move((x + to_x) / 2, (y + to_y) / 2 + nudge, steps=3)
        mouse.move(to_x, to_y + nudge, steps=3)
        mouse.up()

    def draw(self, day, start, end):
        """Drag over empty space, from just inside the first five minutes to just inside the last."""
        (x, top), (_, bottom), mouse = self.at(day, start), self.at(day, end), self.page.mouse
        mouse.move(x, top + 2)
        mouse.down()
        mouse.move(x, bottom - 2, steps=5)
        mouse.up()

    def drag_edge(self, edge, day, clock, to):
        """Drag the top or bottom edge that's at this time. Returns what the choices say."""
        self.drag((day, clock), (day, to), nudge=2 if edge == "top" else -2)
        choices = self.page.get_by_role("dialog").get_by_role("button")
        expect(choices).to_have_count(2)
        return [" ".join(t.split()) for t in choices.all_inner_texts()]

    def choose(self, verb):
        self.saves(self.page.get_by_role("dialog").get_by_role("button", name=verb).click)

    def value(self, words):
        """Click an underlined value in the card's sentence."""
        self.page.locator("#sentence").get_by_role("button", name=words, exact=True).click()

    def type(self, box, text):
        """Click a box on the card, "Name" or "Length", and type. That replaces a length."""
        self.page.locator({"Name": "#name", "Length": "#typed"}[box]).click()
        self.page.keyboard.type(text)

    def come_back(self):
        """Return from another tab, which refreshes the page."""
        with self.page.expect_response("**/api/state"):
            self.page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self.settle()


def check_golden(name, text):
    path = GOLDEN / name
    if os.environ.get("UPDATE_GOLDEN") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    was = path.read_text() if path.exists() else ""
    diff = "\n".join(difflib.unified_diff(was.splitlines(), text.splitlines(), "golden", "now", lineterm=""))
    assert not diff, f"{path} differs (UPDATE_GOLDEN=1 rewrites it):\n{diff}"


# ---- Schedule

def test_running_late_moves_what_follows_and_undo_puts_it_back(app):
    app.open()
    before = app.state()["entries"]
    app.drag_edge("bottom", "Mon", "16:30", "16:45")
    app.choose("Lengthen")
    assert app.span("work", MON) == (f"{MON} 08:00", f"{MON} 16:45")
    assert app.span("judo", MON) == (f"{MON} 17:00", f"{MON} 18:30")
    assert "work +15 min" in app.said() and "judo to 5pm" in app.said()
    app.undo()
    assert app.state()["entries"] == before
    assert "Undid: work +15 min" in app.said()


def test_one_event_is_current_until_you_leave_for_the_next(app):
    """judo is at 4:45, with 15 minutes of travel."""
    app.open(now=f"{MON} 16:29")
    assert app.bar() == "work Mon 8am – 4:30pm Current" and app.outlined() == ["work"]
    app.wait_until(f"{MON} 16:30")
    assert app.bar() == "judo Mon 4:45pm – 6:15pm Current" and app.outlined() == ["judo"]
    app.wait_until(f"{MON} 18:30")
    assert app.outlined() == ["judo"]  # nothing has begun since


def test_a_line_shows_what_time_it_is(app):
    page = app.open()
    line = page.locator(".fc-timegrid-now-indicator-line")
    assert abs(line.bounding_box()["y"] - app.at("Mon", "16:00")[1]) < 2


def test_the_line_is_at_the_right_time_as_soon_as_you_look_again(app):
    """A phone that's asleep stops the page's timers, so the line can't count on them."""
    page = app.open()
    for date, day, time in [(MON, "Mon", "17:30"), (TUE, "Tue", "09:15")]:
        app.wait_until(f"{date} {time}")
        line, (x, y) = page.locator(".fc-timegrid-now-indicator-line").bounding_box(), app.at(day, time)
        assert abs(line["y"] - y) < 2 and line["x"] < x < line["x"] + line["width"]


def test_doing_it_later_plans_it_after_the_time_it_is(app):
    app.open(now=f"{MON} 17:30")
    app.event("judo", "Mon").click()
    app.click("Didn't happen")
    assert app.span("judo", MON)[0] > f"{MON} 17:30"


def test_extra_clicks_during_a_replan_are_ignored(app):
    page, held = app.open(), []
    app.event("judo", "Mon").click()
    app.click("Pin")
    app.event("judo", "Tue").click()
    app.click("Pin")
    page.route("**/api/undo", held.append)
    box = page.get_by_role("button", name="Undo", exact=True).bounding_box()
    click = lambda: page.mouse.click(box["x"] + 5, box["y"] + 5)
    with page.expect_request("**/api/undo"):
        click()
    click()
    click()
    app.saves(lambda: held[0].continue_())
    assert len(held) == 1 and app.entry("judo", MON)["pinned"]


def test_dragging_an_upcoming_event_says_where_its_wanted_and_pinning_holds_it_there(app):
    app.open()
    app.saves(lambda: app.drag(("Sun", "10:00"), ("Sat", "13:00"), GRAB))
    yoga = app.entry("yoga", "2026-12-20")
    assert (yoga["start"], yoga["end"], yoga["pinned"]) == ("2026-12-19 13:00", "2026-12-19 14:00", False)
    assert app.drawn("yoga") == ["Wed", "Sat"]
    app.event("yoga", "Sat").click()
    app.click("Pin")
    assert app.entry("yoga", "2026-12-20")["pinned"] and app.pins("yoga") == ["Sat"]
    app.event("yoga", "Sat").click()
    app.click("Unpin")
    assert app.span("yoga", "2026-12-20")[0] == "2026-12-19 13:00" and app.pins("yoga") == []


def test_one_night_can_be_unpinned_without_the_others(app):
    app.open()
    assert app.pins("sleep") == DAYS and app.pins("judo") == []
    app.event("sleep", "Tue").last.click()  # the first piece is the end of Monday's
    app.click("Unpin")
    assert app.pins("sleep") == [d for d in DAYS if d != "Tue"]
    app.saves(lambda: app.drag(("Tue", "23:00"), ("Tue", "23:20"), GRAB))
    assert app.span("sleep", TUE)[0] == f"{TUE} 22:20" and app.pins("sleep") == [d for d in DAYS if d != "Tue"]
    app.event("sleep", "Tue").last.click()
    app.click("Pin")
    assert app.pins("sleep") == DAYS


ERRAND = '\n[[event]]\nname = "errand"\nwhen = ["2026-12-19 15:00"]\nminutes = "30m"\nslide = "3d"\npriority = 50\n'


SAME = [("judo", MON, "Mon"), ("errand", "2026-12-19", "Sat"), ("work", TUE, "Tue"), ("dentist", THU, "Thu")]


@pytest.mark.parametrize("name, date, day", SAME)
def test_every_event_is_moved_pinned_and_edited_the_same_way(app, name, date, day):
    """judo and work are weekly, errand and dentist were added. judo and errand can move, work and dentist never do."""
    page, never = app.open(toml=WEEK + DENTIST + ERRAND), name in ("work", "dentist")
    sent = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    app.event(name, day).click()
    assert app.buttons("#ops") == (["Cancel", "Unpin"] if never else ["Do it later", "Cancel", "Pin"]) + ["Edit"]
    expect(page.locator("#card")).to_be_hidden()
    assert ("always" in app.event(name, day).get_attribute("class")) == never  # the small gray pin

    start = app.entry(name, date)["start"]
    app.click("Unpin" if never else "Pin")
    assert (day in app.pins(name)) != never and app.entry(name, date)["start"] == start
    app.event(name, day).click()
    app.click("Pin" if never else "Unpin")
    assert (day in app.pins(name)) == never

    page.keyboard.press("Escape")
    app.saves(lambda: app.drag((day, app.entry(name, date)["start"][11:]), ("Sun", "15:00"), GRAB))
    moved = app.entry(name, date)
    assert (moved["start"], moved["pinned"]) == ("2026-12-20 15:00", never)
    assert sent and all(url.endswith("/api/edit") for url in sent)  # all of it about this one, never the desiderata

    app.event(name, "Sun").click()
    page.locator("#ops").get_by_role("button", name="Edit").click()
    expect(page.locator("#card")).to_be_visible()
    expect(page.locator("#ops")).to_be_hidden()
    expect(page.locator("#every")).to_be_visible(visible=name in ("judo", "work"))
    page.keyboard.press("Escape")
    app.event(name, "Sun").click()  # it starts with the box again
    expect(page.locator("#card")).to_be_hidden()


def test_pinning_an_added_event_forgets_nothing_about_it(app):
    app.open(toml=WEEK + ERRAND)
    before = app.want("errand")
    app.event("errand", "Sat").click()
    app.click("Pin")
    app.event("errand", "Sat").click()
    app.click("Unpin")
    assert app.want("errand") == before and before["priority"] == 50 and before["slide"] == 3 * 1440


def test_a_weekly_event_edited_from_the_calendar_changes_every_week(app):
    page = app.open()
    app.event("judo", "Mon").click()
    page.locator("#ops").get_by_role("button", name="Edit").click()
    expect(page.locator("#every")).to_contain_text("every judo")
    assert page.locator("#every").bounding_box()["y"] < page.locator("#sentence").bounding_box()["y"]  # a phone may not show the end
    app.value("60")
    app.saves(lambda: page.get_by_label("Priority").fill("65"))
    assert app.want("judo")["priority"] == 65
    page.get_by_label("Name").fill("climbing")
    app.saves(lambda: page.keyboard.press("Enter"))
    expect(page.locator("#card")).to_be_visible()  # it's still about the same one
    assert "climbing" in page.input_value("#name") and app.entry("climbing", MON)


def test_after_moving_an_added_event_its_card_says_the_new_time(app):
    page = app.open(toml=WEEK + DENTIST)
    app.saves(lambda: app.drag(("Thu", "17:00"), ("Sat", "13:00"), 10))
    app.event("dentist", "Sat").click()
    page.locator("#ops").get_by_role("button", name="Edit").click()
    assert app.sentence().startswith("Once, exactly on Saturday, Dec 19 at 1pm, for 30 min.")
    app.value("Saturday, Dec 19")
    page.get_by_label("Day").fill("2026-12-20")
    app.saves(lambda: page.locator("#ask").click())
    assert app.span("dentist", "2026-12-20") == ("2026-12-20 13:00", "2026-12-20 13:30")  # the time of day you moved it to


def test_an_added_event_can_be_cancelled_and_put_back(app):
    app.open(toml=WEEK + DENTIST)
    app.event("dentist", "Thu").click()
    app.click("Cancel")
    assert not app.entry("dentist", THU)["happened"]
    app.event("dentist", "Thu").first.click()
    app.click("Put it back")
    assert app.entry("dentist", THU)["happened"]


def test_an_added_event_with_no_room_opens_its_card(app):
    page = app.open(toml=WEEK + ERRAND.replace("30m", "20h").replace("3d", "1h"))
    assert "start" not in app.entry("errand", "2026-12-19")
    page.evaluate("select('errand@2026-12-19')")
    expect(page.locator("#card")).to_be_visible()


def test_the_current_event_can_be_dragged_when_it_began_at_another_time(app):
    app.open()
    app.saves(lambda: app.drag(("Mon", "10:00"), ("Mon", "09:00"), GRAB))
    assert app.span("work", MON) == (f"{MON} 07:00", f"{MON} 15:30")
    app.undo()
    app.saves(lambda: app.drag(("Mon", "10:00"), ("Mon", "19:00"), GRAB))  # you haven't even left yet
    work = app.entry("work", MON)
    assert (work["start"], work["started"], work["pinned"]) == (f"{MON} 17:00", False, True)


ODD = ERRAND.replace("12-19 15:00", "12-20 13:07")  # as when the plan was made at such a minute


@pytest.mark.parametrize("to, lands", [("13:17", "13:15"), ("14:07", "14:05"), ("12:57", "13:00"), ("12:07", "12:10")])
def test_an_event_at_an_odd_minute_is_dragged_to_a_round_time(app, to, lands):
    app.open(toml=WEEK + ODD)
    app.saves(lambda: app.drag(("Sun", "13:07"), ("Sun", to), GRAB))
    assert app.span("errand", "2026-12-20") == (f"2026-12-20 {lands}", fmt(minutes_at(f"2026-12-20 {lands}") + 30))


def test_an_event_at_an_odd_minute_stays_there_if_its_put_back(app):
    page = app.open(toml=WEEK + ODD)
    before = app.state()["entries"]
    x, y = app.at("Sun", "13:24")
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, app.at("Sun", "15:00")[1], steps=3)
    page.mouse.move(x, y, steps=3)
    page.mouse.up()
    page.wait_for_timeout(300)  # it may or may not save something
    app.settle()
    assert app.state()["entries"] == before
    expect(app.event("errand", "Sun")).to_contain_text("1:07pm")


@pytest.mark.parametrize("edge, at, to, says", [
    ("bottom", "13:37", "14:37", ["Shift 2:05pm – 2:35pm", "Lengthen 1:07pm – 2:35pm"]),
    ("top", "13:07", "12:07", ["Shift 12:10pm – 12:40pm", "Lengthen 12:10pm – 1:37pm"]),
])
def test_an_edge_at_an_odd_minute_is_dragged_to_a_round_time(app, edge, at, to, says):
    app.open(toml=WEEK + ODD)
    assert app.drag_edge(edge, "Sun", at, to) == says


def test_the_ideal_week_is_dragged_to_round_times_too(app):
    app.open("/desiderata", WEEK.replace("Sat 09:00", "Sat 09:07"))
    app.saves(lambda: app.drag(("Sat", "09:07"), ("Sat", "11:07"), GRAB))
    assert app.want("tidying")["when"] == ["Sat 11:05"]


def test_nothing_can_be_dragged_into_the_past(app):
    app.open(now=f"{WED} 12:00")
    before = app.state()["entries"]
    app.saves(lambda: app.drag(("Thu", "18:00"), ("Tue", "18:00"), GRAB))
    assert "past" in app.said() and app.state()["entries"] == before
    assert app.drawn("group") == ["Thu"]


@pytest.mark.parametrize("name, day, date, edge, at, to, says, shifted, resized", [
    ("work", "Mon", MON, "top", "08:00", "09:00", ["Shift 9am – 5:30pm", "Shorten 9am – 4:30pm"], ("09:00", "17:30"), ("09:00", "16:30")),
    ("call", "Mon", MON, "bottom", "20:00", "20:30", ["Shift 7:30pm – 8:30pm", "Lengthen 7pm – 8:30pm"], ("19:30", "20:30"), ("19:00", "20:30")),
    ("dentist", "Thu", THU, "bottom", "17:30", "17:45", ["Shift 5:15pm – 5:45pm", "Lengthen 5pm – 5:45pm"], ("17:15", "17:45"), ("17:00", "17:45")),
], ids=["started", "upcoming", "one-off"])
def test_dragging_an_edge_asks_whether_to_shift_or_resize(app, name, day, date, edge, at, to, says, shifted, resized):
    page = app.open(toml=WEEK + DENTIST)
    before, shown = app.state()["entries"], app.event(name, day).text_content()
    assert app.drag_edge(edge, day, at, to) == says
    page.keyboard.press("Escape")
    expect(app.event(name, day)).to_have_text(shown)
    assert app.state()["entries"] == before
    for verb, (start, end) in [("Shift", shifted), (says[1].split()[0], resized)]:
        app.drag_edge(edge, day, at, to)
        app.choose(verb)
        assert app.span(name, date) == (f"{date} {start}", f"{date} {end}")
        page.keyboard.press("Escape")
        app.undo()
    assert app.state()["entries"] == before


def test_sleeping_late_the_start_of_last_night_can_be_dragged_past_now(app):
    app.open(now=f"{TUE} 00:30")
    assert app.bar().startswith("sleep")
    app.drag_edge("top", "Mon", "22:00", "01:00")
    app.choose("Shorten")
    sleep = app.entry("sleep", MON)
    assert (sleep["start"], sleep["end"], sleep["started"]) == (f"{TUE} 01:00", f"{TUE} 07:00", False)


def test_do_it_later_plans_an_upcoming_event_for_another_time(app):
    app.open()
    app.event("judo", "Mon").click()
    app.click("Do it later")
    assert app.entry("judo", MON)["start"] > f"{MON} 16:45"
    assert "do judo later" in app.said() and "judo to" in app.said()


def test_cancel_crosses_it_out_and_put_it_back_reverses_that(app):
    app.open()
    app.event("judo", "Mon").click()
    was = app.span("judo", MON)
    app.click("Cancel")
    assert not app.entry("judo", MON)["happened"] and app.span("judo", MON) == was
    assert "cancel judo" in app.said() and app.buttons("#ops") == []
    app.event("judo", "Mon").first.click()  # something else may have taken its time, beside it
    app.click("Put it back")
    assert app.entry("judo", MON)["happened"] and app.span("judo", MON) == was


@pytest.mark.parametrize("name, day, now, offered", [
    ("judo", "Mon", f"{MON} 16:00", ["Do it later", "Cancel", "Pin", "Edit"]),
    ("judo", "Mon", f"{MON} 16:35", ["Do it later", "Cancel"]),  # on the way there
    ("work", "Tue", f"{MON} 16:00", ["Cancel", "Unpin", "Edit"]),  # it never moves, so it can't be done later
    ("judo", "Mon", f"{MON} 17:00", ["Didn't happen", "Cancel"]),
    ("work", "Mon", f"{MON} 16:00", ["Didn't happen"]),
    ("work", "Mon", f"{MON} 17:00", ["Didn't happen"]),
])
def test_clicking_an_event_offers_only_what_means_something_for_it(app, name, day, now, offered):
    page = app.open(now=now)
    app.event(name, day).first.click()
    assert page.inner_text("#ops").startswith(name) and app.buttons("#ops") == offered
    page.keyboard.press("Escape")
    assert app.buttons("#ops") == []


def test_the_page_stays_quiet_until_you_ask(app):
    page = app.open()
    assert app.buttons("#bar") == ["Undo", "+", "⋯"]
    assert app.buttons("#ops") == [] and app.buttons(".fc-toolbar") == ["", "Now", ""]  # the arrows are icons
    page.get_by_role("button", name="More", exact=True).click()
    assert app.buttons("#menu") == ["Redo", "Priorities", "Start over"]
    page.keyboard.press("Escape")
    assert app.buttons("#menu") == []


def test_what_moved_into_the_menu_still_works(app):
    app.open()
    app.event("judo", "Mon").click()
    app.click("Pin")
    app.undo()
    app.saves(lambda: app.pick("Redo"))
    assert app.entry("judo", MON)["pinned"]
    app.saves(lambda: app.pick("Start over"))
    assert "Started over" in app.said()
    app.pick("Desiderata")
    app.page.wait_for_url("**/desiderata")


def test_now_returns_to_the_current_event_from_another_week(app):
    page = app.open()
    page.get_by_role("button", name="Next week").click()
    assert app.outlined() == []
    page.get_by_role("button", name="Now", exact=True).click()
    assert app.outlined() == ["work"]


def test_the_box_sits_by_its_event_without_covering_its_edges(app):
    page = app.open()
    app.event("judo", "Mon").click()
    box, event = page.locator("#ops").bounding_box(), app.event("judo", "Mon").bounding_box()
    assert box["y"] + box["height"] <= event["y"] and event["y"] - box["y"] - box["height"] < 12
    assert box["x"] < event["x"] + event["width"] / 2 < box["x"] + box["width"]


def test_drawing_on_the_schedule_adds_a_one_off_at_exactly_that_time(app):
    page = app.open()
    app.draw("Thu", "17:00", "17:45")
    app.type("Name", "haircut")
    app.saves(lambda: page.keyboard.press("Enter"))
    haircut = app.want("haircut")
    assert haircut["when"] == [f"{THU} 17:00"] and haircut["minutes"] == 45 and haircut["fixed"]
    assert app.span("haircut", THU) == (f"{THU} 17:00", f"{THU} 17:45") and app.drawn("haircut") == ["Thu"]
    app.goto("/desiderata")
    assert app.drawn("haircut") == []  # it isn't part of the ideal week


def test_a_one_off_as_near_as_possible_goes_where_theres_room(app):
    page = app.open()
    page.get_by_role("button", name="Add event", exact=True).click()
    app.type("Name", "errand")
    page.get_by_label("Day").fill(WED)
    page.get_by_label("Time", exact=True).fill("14:00")
    page.get_by_role("button", name="As near as possible", exact=True).click()
    app.click("Add")
    errand, work = app.entry("errand", WED), app.span("work", WED)
    assert app.want("errand")["when"] == [f"{WED} 14:00"] and not app.want("errand")["fixed"]
    assert errand["start"] >= work[1] or errand["end"] <= work[0]
    assert "It's Wednesday, Dec 16 at" in app.said()

    page.locator("#ops").get_by_role("button", name="Edit").click()
    app.value("as near as possible")
    app.saves(page.locator("#card").get_by_role("button", name="Now", exact=True).click)
    assert app.want("errand")["when"] == [f"{MON} 16:00"]
    assert "as soon as possible" in app.sentence()
    assert f"{MON} 16:30" <= app.entry("errand", MON)["start"] < f"{WED} 00:00"


def test_an_event_added_for_now_can_start_this_minute(app):
    page = app.open(now="2026-12-19 13:00")  # free until 3pm
    page.get_by_role("button", name="Add event", exact=True).click()
    app.type("Name", "errand")
    assert "It's Saturday, Dec 19 at 1pm." in app.landing()
    assert len(app.event("New event", "Sat").all()) == 1  # its name until you add it. Not drawn twice
    app.click("Add")
    assert "It's Saturday, Dec 19 at 1pm." in app.said()
    assert page.inner_text("#ops").startswith("errand") and app.bar().startswith("errand")


def test_an_event_can_come_right_after_another_one(app):
    page = app.open()
    page.get_by_role("button", name="Add event", exact=True).click()
    app.type("Name", "folding")
    kinds = page.get_by_label("After", exact=True)
    assert kinds.input_value() == ""
    choices = [t.split(",")[0] for t in kinds.locator("option:not([value=''])").all_inner_texts()]
    assert choices[:3] == ["work", "judo", "call"]  # what's on, then what's coming, in order
    kinds.select_option(f"judo@{MON}")
    expect(page.locator("#sentence")).to_contain_text("as soon as possible after judo on Monday, Dec 14")
    end = app.span("judo", MON)[1]
    home = app.entry("judo", MON)["after"]
    says = app.landing()
    app.click("Add")
    folding = app.entry("folding", MON)
    assert minutes_at(folding["start"]) - minutes_at(end) == home
    assert says.split(". ")[0] in app.said()

    # work runs late: both go later, in the same order. The call is more important, so that goes in between
    app.drag_edge("bottom", "Mon", "16:30", "17:30")
    app.choose("Lengthen")
    judo, call, later = app.span("judo", MON), app.span("call", MON), app.span("folding", MON)
    assert judo[1] < call[0] and call[1] == later[0] > folding["start"]


def test_what_an_event_comes_after_can_be_changed_and_taken_off(app):
    page = app.open()
    page.get_by_role("button", name="Add event", exact=True).click()
    app.type("Name", "folding")
    page.get_by_label("After", exact=True).select_option(f"judo@{MON}")
    app.click("Add")
    planned = app.span("folding", MON)

    page.locator("#ops").get_by_role("button", name="Edit").click()
    app.value("judo on Monday, Dec 14")
    after = page.get_by_label("After", exact=True)
    assert after.input_value() == f"judo@{MON}" and "folding" not in " ".join(after.locator("option").all_inner_texts())
    app.saves(lambda: after.select_option(f"call@{WED}"))
    assert app.want("folding")["follows"] == f"call@{WED}" and "after call on Wednesday, Dec 16" in app.sentence()
    app.undo()
    assert app.span("folding", MON) == planned

    app.event("folding", "Mon").click()
    page.locator("#ops").get_by_role("button", name="Edit").click()
    app.value("judo on Monday, Dec 14")
    app.saves(page.get_by_role("button", name="As near as possible", exact=True).click)
    assert app.want("folding")["follows"] is None and app.span("folding", MON) == planned
    assert "as near as possible to Monday, Dec 14" in app.sentence()


def test_the_card_says_why_it_has_to_wait_after_the_other_one(app):
    page = app.open(toml=FULL_EVENING, now=f"{MON} 20:00")
    page.get_by_role("button", name="Add event", exact=True).click()
    page.get_by_label("After", exact=True).select_option(f"supper@{MON}")
    assert app.landing() == "It's Monday, Dec 14 at 10pm."
    app.value("1 hour")
    page.locator("#choices").get_by_role("button", name="2 hours", exact=True).click()
    expect(page.locator("#landing")).to_have_text(re.compile("^It's Tuesday, Dec 15 at 7am. The longest free stretch until then is 1 hour."))


def test_a_new_event_given_a_time_no_longer_comes_after(app):
    page = app.open()
    page.get_by_role("button", name="Add event", exact=True).click()
    app.type("Name", "folding")
    page.get_by_label("After", exact=True).select_option(f"call@{WED}")
    app.landing()
    page.get_by_label("Day").fill("2026-12-19")
    page.get_by_label("Time", exact=True).fill("14:00")
    page.get_by_role("button", name="As near as possible", exact=True).click()
    expect(page.locator("#sentence")).to_contain_text("as near as possible to Saturday, Dec 19 at 2pm")
    app.click("Add")
    assert app.want("folding")["follows"] is None


FULL_EVENING = """
[[event]]
name = "sleep"
when = ["daily 23:00"]
minutes = "8h"
fixed = true

[[event]]
name = "supper"
when = ["Mon 21:00"]
minutes = "45m"
after = "15m"
fixed = true
"""


def test_the_card_says_why_an_event_lands_on_a_later_day(app):
    page = app.open(toml=FULL_EVENING, now=f"{MON} 20:00")  # free 8 to 9pm, and 10 to 11pm
    page.get_by_role("button", name="Add event", exact=True).click()
    assert app.landing() == "It's Monday, Dec 14 at 8pm."

    def with_(value, answer):
        was = app.landing()
        app.value(value)
        page.locator("#choices").get_by_role("button", name=answer, exact=True).click()
        expect(page.locator("#landing")).not_to_have_text(was)
        return app.landing()

    why = "It's Tuesday, Dec 15 at 7am. The longest free stretch until then is 1 hour. "
    assert with_("1 hour", "3 hours") == why + "Let it shrink to fit it in sooner."
    assert with_("can't shrink", "1 hour") == "It's Monday, Dec 14 at 8pm."  # and it does

    page.locator("#sentence button[data-field=minutes]").click()
    app.type("Length", "10h")
    page.keyboard.press("Enter")
    expect(page.locator("#landing")).to_contain_text("Tuesday")
    app.value("1 hour")
    page.get_by_role("button", name="Can't shrink", exact=True).click()
    expect(page.locator("#landing")).to_have_text(why.strip())  # losing 9 hours is worse than waiting 11


def test_why_it_lands_later_counts_its_travel(app):
    page = app.open(toml=FULL_EVENING, now=f"{MON} 20:00")
    page.get_by_role("button", name="Add event", exact=True).click()
    page.get_by_role("button", name="Add travel time").click()
    page.locator("#choices").get_by_role("button", name="30 min", exact=True).click()
    expect(page.locator("#landing")).to_have_text("It's Tuesday, Dec 15 at 7:30am. The longest free stretch until then is 1 hour, "
                                                  "and it needs 1h 30m with travel. Let it shrink to fit it in sooner.")


def test_the_card_says_when_nothing_is_free_until_it_lands(app):
    page = app.open(toml=FULL_EVENING, now=f"{MON} 23:00")
    page.get_by_role("button", name="Add event", exact=True).click()
    assert app.landing() == "It's Tuesday, Dec 15 at 7am. There's no free time until then."


def test_nothing_puts_you_in_a_text_box_until_you_click_it(app):
    def free():
        assert page.evaluate("!document.activeElement.matches('input')")

    page = app.open()
    page.get_by_role("button", name="Add event", exact=True).click()
    free()
    app.value("1 hour")
    free()
    app.value("as soon as possible")
    free()
    page.keyboard.press("Escape")  # and the keys still work: it closes the picker, then the card
    expect(page.locator("#picker")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator("#card")).to_be_hidden()
    app.draw("Thu", "17:00", "17:45")
    free()
    app.goto("/desiderata")
    app.draw("Sun", "13:00", "14:30")
    free()


def ask_for_an_errand(app, clock="14:00"):
    app.page.get_by_role("button", name="Add event", exact=True).click()
    app.type("Name", "errand")
    app.page.get_by_label("Day").fill(WED)
    app.page.get_by_label("Time", exact=True).fill(clock)
    app.page.get_by_role("button", name="As near as possible", exact=True).click()


def test_before_adding_you_see_where_it_would_land_and_nothing_is_saved(app):
    page = app.open()
    before = app.state()
    ask_for_an_errand(app)  # in the middle of work
    says = app.landing()
    shown = app.event("errand", "Wed")
    expect(shown).to_have_class(re.compile("draft"))
    spot = shown.bounding_box()["y"] - app.at("Wed", "14:00")[1]
    assert app.state() == before
    app.click("Add")
    start = app.span("errand", WED)[0]
    assert start != f"{WED} 14:00" and abs(app.event("errand", "Wed").bounding_box()["y"] - app.at("Wed", "14:00")[1] - spot) < 2
    assert says.split(". ")[0] in app.said()  # the same day and time, in the same words


def test_the_preview_shows_what_would_move_and_escape_drops_it(app):
    page = app.open()
    before, was = app.state(), app.event("judo", "Mon").bounding_box()
    app.draw("Mon", "16:30", "17:15")
    app.type("Name", "haircut")
    assert "Moves judo to" in app.landing() and "judo" in app.outlined()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")  # the first one closes the picker
    expect(page.locator("#card")).to_be_hidden()
    assert app.state() == before and app.event("judo", "Mon").bounding_box() == was and app.outlined() == ["work"]


def test_the_preview_follows_every_change_to_the_card(app):
    page = app.open()
    ask_for_an_errand(app)
    first = app.landing()
    app.value("1 hour")
    page.locator("#choices").get_by_role("button", name="3 hours", exact=True).click()
    expect(page.locator("#landing")).not_to_have_text(first)
    assert app.landing() != first


def test_a_preview_that_arrives_after_the_card_closed_changes_nothing(app):
    page, held = app.open(), []
    was = app.event("judo", "Mon").bounding_box()
    page.route("**/api/preview", held.append)
    with page.expect_request("**/api/preview"):
        app.draw("Mon", "16:30", "17:15")
    page.get_by_label("Close").click()
    try:
        held[0].continue_()
    except sync_api.Error:
        pass  # the page has already given up on it
    page.wait_for_timeout(300)
    assert app.event("judo", "Mon").bounding_box() == was and page.locator(".fc-event.draft").count() == 0


def test_the_preview_says_why_an_event_cant_be_added(app):
    page = app.open()
    app.draw("Thu", "17:00", "17:45")
    app.type("Name", "judo")
    page.keyboard.press("Tab")
    expect(page.locator("#landing")).to_have_text("There's already an event called judo.")


def test_an_event_called_new_event_is_no_obstacle_to_the_next_one(app):
    """An unnamed one needs some name to be previewed with."""
    app.open(toml=WEEK + DENTIST.replace("dentist", "New event"))
    app.page.get_by_role("button", name="Add event", exact=True).click()
    assert "It's Monday" in app.landing()
    assert app.page.locator(".fc-event.draft .fc-event-title").inner_text() == "New event"


def test_adding_an_event_that_can_move_shows_it_among_the_priorities(app):
    page = app.open()
    line = page.locator("#line")
    ask_for_an_errand(app)
    app.landing()
    chip = line.get_by_role("button", name="errand", exact=True)
    expect(chip).to_be_visible()
    expect(line.get_by_role("button", name="judo", exact=True)).to_be_disabled()  # going to judo would throw the card away
    was = chip.bounding_box()["x"]
    app.value("50")
    page.get_by_label("Priority").fill("90")
    assert chip.bounding_box()["x"] > was + 100
    app.value("as near as possible")
    page.get_by_role("button", name="Exactly then").click()
    expect(line).to_be_hidden()  # it never moves, so it has no priority
    page.get_by_role("button", name="As near as possible").click()
    expect(line).to_be_visible()
    page.get_by_role("button", name="Discard").click()
    expect(line).to_be_hidden()


@pytest.mark.parametrize("height", [1300, 620])
def test_the_card_never_covers_the_priority_line(app, height):
    page = app.open()
    page.set_viewport_size({"width": 1100, "height": height})
    ask_for_an_errand(app)
    app.landing()
    card, line = page.locator("#card").bounding_box(), page.locator("#line").bounding_box()
    assert card["y"] >= line["y"] + line["height"] and card["y"] + card["height"] <= height
    app.click("Add")  # it can still be reached


def test_a_priority_line_you_opened_stays_open_after_adding(app):
    page = app.open()
    app.pick("Priorities")
    ask_for_an_errand(app)
    app.click("Add")
    expect(page.locator("#line")).to_be_visible()


def test_the_priority_line_shows_when_asked_for_and_hides_when_you_click_elsewhere(app):
    page = app.open()
    line = page.locator("#line")
    expect(line).to_be_hidden()
    app.pick("Priorities")
    expect(line).to_be_visible()
    line.get_by_role("button", name="judo").click()  # using it isn't clicking elsewhere
    expect(line).to_be_visible()
    assert page.inner_text("#ops").startswith("judo")
    app.event("work", "Tue").click()
    expect(line).to_be_hidden()
    box, event = page.locator("#ops").bounding_box(), app.event("work", "Tue").bounding_box()
    assert page.inner_text("#ops").startswith("work") and box["x"] < event["x"] + event["width"] / 2 < box["x"] + box["width"]
    app.pick("Priorities")
    page.keyboard.press("Escape")
    expect(line).to_be_hidden()
    app.pick("Priorities")
    app.pick("Priorities")
    expect(line).to_be_hidden()
    app.pick("Priorities")
    app.goto("/")
    expect(line).to_be_hidden()


# ---- Colors: the page gives each name one

UNNAMED = "rgb(156, 163, 175)"


def names_in(toml):
    return set(re.findall(r'(?m)^name = "(.+)"', toml))


def test_every_name_has_a_color_of_its_own_the_same_on_every_day(app):
    app.open()
    colors = app.colors()
    assert set(colors) == names_in(WEEK) and all(len(c) == 1 for c in colors.values())
    assert len(set.union(*colors.values())) == len(colors) and UNNAMED not in set.union(*colors.values())


def test_a_new_event_is_gray_until_its_named_and_then_keeps_its_color(app):
    app.open()
    before = app.colors()
    app.draw("Thu", "17:00", "17:45")
    app.landing()
    assert app.colors()["New event"] == {UNNAMED}
    app.type("Name", "haircut")
    app.page.keyboard.press("Tab")
    expect(app.event("haircut", "Thu")).to_be_visible()
    app.landing()
    mine = app.colors()["haircut"]
    assert mine not in [*before.values(), {UNNAMED}]
    app.click("Add")
    assert app.colors() == {**before, "haircut": mine}
    app.goto("/")
    assert app.colors() == {**before, "haircut": mine}


def test_an_added_event_keeps_its_color_once_its_over(app):
    app.open(toml=WEEK + DENTIST)
    before = app.colors()
    assert len(set.union(*before.values())) == len(before)
    app.wait_until("2026-12-18 08:00")
    assert app.want("dentist") is None and app.colors() == before


def test_an_events_color_is_the_same_wherever_its_shown(app):
    page = app.open()
    app.event("judo", "Tue").click()
    app.pick("Priorities")
    color = app.color(app.event("judo", "Tue"))
    assert app.color(page.locator("#ops .swatch")) == color
    assert app.color(page.locator("#line").get_by_role("button", name="judo", exact=True)) == color
    page.locator("#ops").get_by_role("button", name="Edit").click()
    assert app.color(page.locator("#card")) == color


def test_with_more_names_than_colors_only_the_extra_ones_repeat(app):
    app.open(toml="".join(f'[[event]]\nname = "event {i}"\nwhen = ["daily {6 + i:02}:00"]\nminutes = "30m"\nfixed = true\n\n' for i in range(18)))
    given = [app.colors()[f"event {i}"].pop() for i in range(18)]
    assert len(set(given[:16])) == 16 == len(set(given))


# ---- Desiderata

def test_the_card_says_what_each_event_is(app):
    """Read tests/golden/browser/sentences.txt as a person would."""
    toml = """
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
name = "judo"
when = ["Mon 17:15", "Tue 17:15", "Fri 17:15"]
minutes = "1h30m"
min_minutes = "1h"
slide = "6d"
before = "15m"
after = "30m"
gap = "20h"
priority = 60
[[event]]
name = "call"
when = ["Wed 18:00", "Sat 17:05"]
minutes = "1h"
slide = "1h"
priority = 80
[[event]]
name = "brunch"
when = ["weekend 10:00"]
minutes = "2h"
slide = "1h30m"
priority = 60
[[event]]
name = "walk"
when = ["Thu 19:00"]
minutes = "45m"
priority = 1
[[event]]
name = "stretch"
when = ["Mon 20:00", "Tue 20:00", "Wed 20:00", "Thu 20:00"]
minutes = "20m"
min_minutes = "10m"
priority = 5
[[event]]
name = "dentist"
when = ["2026-12-17 17:00"]
minutes = "30m"
after = "15m"
fixed = true
[[event]]
name = "errand"
when = ["2026-12-19 13:00"]
minutes = "2h"
min_minutes = "1h"
slide = "3d"
priority = 50
[[event]]
name = "laundry"
when = ["2026-12-14 16:00"]
minutes = "1h"
slide = "7d"
priority = 40
[[event]]
name = "ironing"
when = ["2026-12-16 19:00"]
minutes = "20m"
slide = "7d"
priority = 30
follows = "call@2026-12-16"
"""
    page, said = app.open("/desiderata", toml), []

    def read(name, day):
        app.event(name, day).last.click()
        if page.locator("#ops").is_visible():
            page.locator("#ops").get_by_role("button", name="Edit").click()
        said.append(f"{name}\n{app.sentence()}\n")
        page.get_by_label("Close").click()

    for name, day in [("sleep", "Mon"), ("work", "Mon"), ("judo", "Mon"), ("call", "Wed"), ("brunch", "Sat"), ("walk", "Thu"), ("stretch", "Mon")]:
        read(name, day)
    app.goto("/")
    for name in ["dentist", "errand", "laundry", "ironing"]:
        read(name, app.drawn(name)[0])
    check_golden("sentences.txt", "\n".join(said))


def test_an_event_can_be_changed_through_its_card(app):
    page = app.open("/desiderata")
    app.event("tutor", "Tue").click()
    app.value("45 min")
    app.type("Length", "1h15")
    app.saves(lambda: page.keyboard.press("Enter"))
    assert app.want("tutor")["minutes"] == 75 and "length 45m → 1h15m" in app.said()
    app.value("50")
    app.saves(lambda: page.get_by_label("Priority").fill("65"))
    assert app.want("tutor")["priority"] == 65
    app.value("Tuesday")
    app.saves(page.get_by_title("Thu", exact=True).click)
    assert app.want("tutor")["when"] == ["Tue 19:00", "Thu 19:00"] and app.drawn("tutor") == ["Tue", "Thu"]
    app.value("can move")
    app.click("It never moves")
    assert app.want("tutor")["fixed"] and app.want("tutor")["priority"] is None
    assert app.sentence() == "Every Tuesday and Thursday at 7pm, for 1h 15m.\nIt never moves."


NAP = '[[event]]\nname = "nap"\nwhen = ["Mon 14:00"]\nminutes = "20m"\nslide = "5m"\npriority = 50\n'


def test_a_length_can_be_typed_in_many_ways(app):
    page = app.open("/desiderata", NAP)
    app.event("nap", "Mon").click()

    def type_length(text):
        page.locator("#sentence button[data-field=minutes]").click()
        app.type("Length", text)
        page.keyboard.press("Enter")

    for text, minutes in {"1h30m": 90, "1h 45": 105, "1.5h": 90, "45": 45, "2 hours": 120, "50 min": 50, "1D": 1440, "1h5": 65}.items():
        app.saves(lambda: type_length(text))
        assert (text, app.want("nap")["minutes"]) == (text, minutes)
    for text in ["soon", "-5", "h"]:
        type_length(text)
        expect(page.locator("#message")).to_have_text(f"“{text}” isn't a length of time. Try 45m, 1h30m or 6d.")
    assert app.want("nap")["minutes"] == 65


@pytest.mark.parametrize("text", ["2d", "1.2.3h"])
def test_a_length_that_cant_be_used_is_refused_with_a_reason(app, text):
    page = app.open("/desiderata", NAP)
    app.event("nap", "Mon").click()
    app.value("20 min")
    app.type("Length", text)
    page.keyboard.press("Enter")
    expect(page.locator("#message")).to_have_text(re.compile("^(?!Your ideal week|Re-planning|Unprocessable)."), timeout=1000)
    assert app.want("nap")["minutes"] == 20


def test_an_event_can_be_drawn_named_and_deleted(app):
    page = app.open("/desiderata")
    app.draw("Sun", "13:00", "14:30")
    app.type("Name", "reading")
    app.saves(lambda: page.keyboard.press("Enter"))
    assert app.want("reading")["when"] == ["Sun 13:00"] and app.want("reading")["minutes"] == 90
    assert app.drawn("reading") == ["Sun"]
    app.click("Delete")
    assert app.want("reading") is None and app.drawn("reading") == []


def test_past_midnight_a_daily_event_stays_daily_and_weekdays_become_the_next_days(app):
    app.open("/desiderata", """
[[event]]
name = "tea"
when = ["daily 20:00"]
minutes = "1h"
slide = "1h"
priority = 50
[[event]]
name = "news"
when = ["weekdays 22:00"]
minutes = "1h"
slide = "1h"
priority = 50
""")
    app.saves(lambda: app.drag(("Wed", "20:00"), ("Wed", "00:30"), GRAB))
    assert app.want("tea")["when"] == ["daily 00:30"]
    app.saves(lambda: app.drag(("Wed", "22:00"), ("Wed", "01:30"), GRAB))
    assert app.want("news")["when"] == [f"{d} 01:30" for d in ["Tue", "Wed", "Thu", "Fri", "Sat"]]
    assert app.drawn("news") == DAYS[:5]  # still in the columns it was in


def test_dragging_an_edge_of_the_ideal_week_asks_too(app):
    page = app.open("/desiderata")
    before = app.want("tidying")
    assert app.drag_edge("bottom", "Sat", "12:00", "13:00") == ["Shift 10am – 1pm", "Lengthen 9am – 1pm"]
    page.keyboard.press("Escape")
    expect(app.event("tidying", "Sat")).to_contain_text("9am - 12pm")
    assert app.want("tidying") == before
    app.drag_edge("bottom", "Sat", "12:00", "13:00")
    app.choose("Shift")
    assert app.want("tidying") == {**before, "when": ["Sat 10:00"]}
    app.undo()
    app.drag_edge("top", "Sat", "09:00", "10:00")
    app.choose("Shorten")
    assert app.want("tidying") == {**before, "when": ["Sat 10:00"], "minutes": 120, "min_minutes": 120}


def test_dragging_the_line_inside_an_event_sets_how_short_it_can_get(app):
    page = app.open("/desiderata")
    app.event("tidying", "Sat").hover()
    line = app.event("tidying", "Sat").get_by_title("Drag up to let it shrink").bounding_box()
    x, y = line["x"] + line["width"] / 2, line["y"] + line["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + app.at("Sat", "09:00")[1] - app.at("Sat", "10:00")[1], steps=4)
    app.saves(page.mouse.up)
    assert app.want("tidying")["min_minutes"] == 120 and app.want("tidying")["minutes"] == 180


def test_events_that_clash_counting_travel_are_outlined_until_they_dont(app):
    page = app.open("/desiderata", """
[[event]]
name = "work"
when = ["weekdays 08:00"]
minutes = "8h"
fixed = true
[[event]]
name = "class"
when = ["Mon 16:15"]
minutes = "1h"
slide = "1h"
priority = 50
""")
    assert app.outlined() == []
    app.event("class", "Mon").click()
    page.get_by_role("button", name="Add travel time").click()
    app.click("30 min")
    page.get_by_label("Close").click()
    assert sorted(app.outlined()) == ["class", "work"]  # Monday's work, not the other days'
    assert "Clashes with work" in app.event("class", "Mon").get_attribute("title")
    app.undo()
    assert app.outlined() == []


# ---- Known bugs, and what a refresh may not touch

def test_a_name_can_have_an_apostrophe(app):
    page = app.open()
    app.draw("Thu", "17:00", "17:45")
    app.type("Name", "Tutor's birthday")
    app.saves(lambda: page.keyboard.press("Enter"))
    assert app.want("Tutor's birthday")
    app.goto("/")
    assert app.drawn("Tutor's birthday") == ["Thu"]


def test_a_card_change_made_during_another_operation_is_applied_after_it(app):
    page, held = app.open("/desiderata"), []
    app.event("tidying", "Sat").click()
    app.value("3 hours")
    app.click("2 hours")
    page.get_by_label("Close").click()
    app.event("tutor", "Tue").click()
    app.value("45 min")
    page.route("**/api/undo", held.append)
    with page.expect_request("**/api/undo"):
        page.get_by_role("button", name="Undo").click()
    page.get_by_role("button", name="30 min", exact=True).click()
    app.saves(lambda: held[0].continue_())
    assert app.want("tidying")["minutes"] == 180
    page.wait_for_timeout(300)  # the change follows on its own, or never
    app.settle()
    assert app.want("tutor")["minutes"] == 30


def test_after_dragging_weekdays_sideways_whats_drawn_is_whats_saved(app):
    page = app.open("/desiderata", '[[event]]\nname = "news"\nwhen = ["weekdays 12:00"]\nminutes = "1h"\nfixed = true\n')
    app.drag(("Tue", "12:00"), ("Wed", "12:00"), GRAB)
    page.wait_for_timeout(300)  # it may or may not save something
    app.settle()
    days = {"weekdays": DAYS[:5], "weekend": DAYS[5:], "daily": DAYS}
    saved = [d for w in app.want("news")["when"] for d in days.get(w.split()[0], [w.split()[0]])]
    assert app.drawn("news") == sorted(saved, key=DAYS.index)


def test_a_refresh_keeps_a_half_typed_length(app):
    page = app.open("/desiderata")
    app.event("tutor", "Tue").click()
    app.value("45 min")
    app.type("Length", "1h1")
    app.come_back()
    page.keyboard.type("5")
    app.saves(lambda: page.keyboard.press("Enter"))
    assert app.want("tutor")["minutes"] == 75


def test_a_refresh_keeps_a_half_typed_name(app):
    page = app.open("/desiderata")
    app.event("tutor", "Tue").click()
    page.get_by_label("Name").fill("moth")
    app.come_back()
    expect(page.get_by_label("Name")).to_have_value("moth", timeout=500)


def test_after_dragging_a_one_off_its_card_leaves_the_buttons_free(app):
    page = app.open(toml=WEEK + DENTIST)
    app.drag_edge("bottom", "Thu", "17:30", "17:45")
    app.choose("Shift")
    page.get_by_role("button", name="Undo").click(trial=True, timeout=500)


def test_an_event_lands_where_its_dragged_wherever_its_grabbed(app):
    app.open("/desiderata")
    app.saves(lambda: app.drag(("Sat", "09:00"), ("Sat", "11:00"), grab=27))
    assert app.want("tidying")["when"] == ["Sat 11:00"]
