"""Both pages on a phone: a narrow screen, used with a finger. Everything else about them is in test_browser.py and test_phone_page.py.

BROWSER=webkit runs them in the engine of the iPhone's Safari, except those that hold or drag: only Chrome can be given a moving finger.
"""
import os

import pytest
from test_browser import DENTIST, MON, TUE, WED, WEEK, expect
from test_phone_page import PhoneApp, app, chrome, planned, server, test_browser  # noqa: F401  fixtures

moving = pytest.mark.skipif(os.environ.get("BROWSER") == "webkit", reason="WebKit's test version has no way to move a finger")
PAGES = ["/", "/desiderata"]
HOLD = 600  # ms: longer than the page's own HOLD


@pytest.fixture(params=[(390, 664), (375, 560)], ids=["iPhone", "small iPhone"])
def context(request, chrome):  # noqa: F811
    width, height = request.param
    context = chrome.new_context(viewport={"width": width, "height": height}, device_scale_factor=2, has_touch=True, is_mobile=True,
                                 locale="en-US", timezone_id="America/New_York", reduced_motion="reduce", service_workers="block")
    context.set_default_timeout(4000)
    yield context
    context.close()


# ---- What a finger does

class Finger:
    def __init__(self, page):
        self.page, self.cdp = page, page.context.new_cdp_session(page)

    def __call__(self, kind, x=0, y=0):
        self.cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}]})

    def drag(self, start, end, hold=0, steps=8, pause=16):
        (x, y), (to_x, to_y) = start, end
        self("touchStart", x, y)
        self.page.wait_for_timeout(hold)
        for i in range(1, steps + 1):
            self("touchMove", x + (to_x - x) * i / steps, y + (to_y - y) * i / steps)
            self.page.wait_for_timeout(pause)
        self("touchEnd")


def event(app, name):  # noqa: F811
    title = app.page.locator(".fc-event-title", has_text=test_browser.re.compile(f"^{name}$"))
    return app.page.locator(".fc-timegrid-event").filter(has=title)


def at(app, clock):  # noqa: F811
    """Where a time is on screen, scrolled into view."""
    h, m = map(int, clock.split(":"))
    lane = app.page.locator(f'.fc-timegrid-slot-lane[data-time="{h:02}:{30 * (m // 30):02}:00"]')
    lane.evaluate("e => e.scrollIntoView({ block: 'center' })")
    box = lane.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] * (m % 30) / 30


def hour(app):  # noqa: F811
    return app.page.locator(".fc-timegrid-slot-lane").first.bounding_box()["height"] * 2


def day(app):  # noqa: F811
    """The one day on screen."""
    columns = app.page.locator(".fc-timegrid-col[data-date]")
    expect(columns).to_have_count(1)
    return columns.get_attribute("data-date")


def tap_day(app, name):  # noqa: F811
    app.page.locator("#days").get_by_role("button", name=name).tap()


def seen(app, selector):  # noqa: F811
    """What a tap in the middle of each of these would hit, and its size. Nothing may cover it or push it off the screen."""
    return app.page.evaluate("""selector => [...document.querySelectorAll(selector)].filter(e => e.checkVisibility()).map(e => {
        const b = e.getBoundingClientRect(), hit = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
        return { what: e.textContent || e.id, reachable: e.contains(hit) && b.left >= 0 && b.right <= innerWidth && b.bottom <= innerHeight,
                 width: b.width, height: b.height }; })""", selector)


def assert_easy_to_tap(app, selector, height=44):  # noqa: F811
    found = seen(app, selector)
    assert found
    for b in found:
        assert b["reachable"] and b["height"] >= height and b["width"] >= 40, b
    return [b["what"] for b in found]


# ---- One day at a time

@pytest.mark.parametrize("path", PAGES)
def test_everything_fits_across_the_screen(app, path):  # noqa: F811
    app.open(path)
    assert_easy_to_tap(app, "#bar > button, #bar nav a, #days button")
    assert app.page.evaluate("[...document.querySelectorAll('#target *')].every(e => e.scrollWidth <= e.clientWidth + 1 || !e.clientWidth)")
    assert app.page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_it_opens_on_the_current_event(app):  # noqa: F811
    app.open(now=f"{TUE} 20:00")
    assert day(app) == TUE
    expect(app.page.locator(".fc-event.current")).to_be_in_viewport()


def test_in_a_long_event_it_opens_on_the_time_it_is(app):  # noqa: F811
    app.open(now=f"{MON} 16:00")
    expect(app.page.locator('.fc-timegrid-slot-lane[data-time="16:00:00"]')).to_be_in_viewport()


def test_a_tap_goes_to_another_day_and_now_comes_back(app):  # noqa: F811
    app.open()
    tap_day(app, "Wed")
    assert day(app) == WED
    app.page.locator("#days").get_by_role("button", name="Now").tap()
    assert day(app) == MON


@moving
def test_a_swipe_goes_to_the_next_day_and_a_swipe_on_the_days_to_the_next_week(app):  # noqa: F811
    app.open()
    before = app.state()
    finger, (_, y) = Finger(app.page), at(app, "12:00")
    finger.drag((300, y), (80, y + 10))
    assert day(app) == TUE
    finger.drag((80, y), (300, y + 10))
    assert day(app) == MON
    box = app.page.locator("#days").bounding_box()
    finger.drag((250, box["y"] + 20), (60, box["y"] + 20))
    assert day(app) == "2026-12-21"
    assert app.state() == before


def test_turned_sideways_it_shows_the_week(app):  # noqa: F811
    app.open()
    app.page.set_viewport_size({"width": 844, "height": 390})
    expect(app.page.locator(".fc-timegrid-col[data-date]")).to_have_count(7)
    expect(app.page.locator("#days")).to_be_hidden()
    app.page.set_viewport_size({"width": 390, "height": 664})
    assert day(app) == MON


# ---- The panels at the bottom

def test_what_you_can_do_with_an_event_is_at_the_bottom_and_doesnt_hide_it(app):  # noqa: F811
    app.open()
    at(app, "18:00")
    event(app, "judo").tap()
    assert_easy_to_tap(app, "#ops button")
    box, judo = app.page.locator("#ops").bounding_box(), event(app, "judo").bounding_box()
    assert box["y"] + box["height"] >= app.page.viewport_size["height"] - 1 and judo["y"] + min(judo["height"], 60) <= box["y"]
    app.saves(app.page.locator("#ops").get_by_role("button", name="Cancel").tap)
    assert not app.entry("judo", MON)["happened"]
    app.saves(app.page.get_by_role("button", name="Undo", exact=True).tap)
    assert app.entry("judo", MON)["happened"]


def test_a_tap_beside_it_closes_it(app):  # noqa: F811
    app.open()
    at(app, "18:00")
    event(app, "judo").tap()
    expect(app.page.locator("#ops")).to_be_visible()
    app.page.touchscreen.tap(20, at(app, "15:00")[1])  # among the hours
    expect(app.page.locator("#ops")).to_be_hidden()


def test_an_event_can_be_added_from_the_card(app):  # noqa: F811
    app.open()
    app.page.get_by_role("button", name="Add event").tap()
    app.page.fill("#name", "errand")
    app.page.keyboard.press("Tab")
    assert "It's Monday" in app.landing()
    assert_easy_to_tap(app, "#addIt")
    card = app.page.locator("#card").bounding_box()
    assert card["x"] >= 0 and card["x"] + card["width"] <= app.page.viewport_size["width"]
    assert card["y"] > 0 and card["y"] + card["height"] <= app.page.viewport_size["height"] + 1
    app.saves(app.page.get_by_role("button", name="Add", exact=True).tap)
    assert app.want("errand")


def test_an_event_can_come_after_another_from_the_card(app):  # noqa: F811
    app.open()
    app.page.get_by_role("button", name="Add event").tap()
    app.page.fill("#name", "folding")
    app.page.locator("#picker").evaluate("e => e.scrollIntoView({ block: 'nearest' })")  # the smallest iPhones have no room for it at first
    assert_easy_to_tap(app, "#onceAfter, #oncePicker button")
    app.page.get_by_label("After", exact=True).select_option(f"judo@{MON}")
    app.landing()
    assert_easy_to_tap(app, "#addIt")
    app.saves(app.page.get_by_role("button", name="Add", exact=True).tap)
    assert app.want("folding")["follows"] == f"judo@{MON}"


def test_the_keyboard_waits_until_you_tap_a_box(app):  # noqa: F811
    """It opens whenever a box has the focus."""
    app.open()
    app.page.get_by_role("button", name="Add event").tap()
    for value, boxes in {"1 hour": "#typed", "as soon as possible": "#onceDay, #onceTime, #onceAfter", "can't shrink": "#typed"}.items():
        app.page.locator("#sentence").get_by_role("button", name=value, exact=True).tap()
        assert app.page.evaluate("!document.activeElement.matches('input')")
        assert all(b["reachable"] for b in seen(app, boxes)), value  # in sight, without scrolling to them
    app.page.locator("#sentence").get_by_role("button", name="1 hour", exact=True).tap()
    app.page.locator("#typed").tap()
    app.page.keyboard.type("2h")  # in place of what was there
    app.page.keyboard.press("Enter")
    expect(app.page.locator("#sentence")).to_contain_text("2 hours")


@pytest.mark.parametrize("path", PAGES)
def test_typing_doesnt_make_the_iphone_zoom_in(app, path):  # noqa: F811
    """It does for text smaller than 16."""
    app.open(path)
    small = app.page.evaluate("""() => [...document.querySelectorAll("input:not([type=range]), select")].filter(e => parseFloat(getComputedStyle(e).fontSize) < 16)
        .map(e => e.id || e.type)""")
    assert small == []


def test_the_first_time_nothing_looks_wrong(app):  # noqa: F811
    app.first()
    expect(app.page.locator("#message")).to_be_hidden()
    assert len(assert_easy_to_tap(app, "#welcome button")) == 2


def test_the_keyboard_doesnt_cover_the_card(app):  # noqa: F811
    """An iPhone's keyboard lies over the page, which hears of it only from visualViewport."""
    app.open()
    app.page.get_by_role("button", name="Add event").tap()
    left = app.page.viewport_size["height"] - 330
    app.page.evaluate(KEYBOARD, left)
    for part in ("#name", "#addIt"):
        box = app.page.locator(part).bounding_box()
        assert box["y"] >= 0 and box["y"] + box["height"] <= left, part
    app.page.evaluate("delete visualViewport.height; visualViewport.dispatchEvent(new Event('resize'))")
    card = app.page.locator("#card").bounding_box()
    assert abs(card["y"] + card["height"] - app.page.viewport_size["height"]) <= 1


KEYBOARD = """left => { Object.defineProperty(visualViewport, 'height', { get: () => left, configurable: true });
    visualViewport.dispatchEvent(new Event('resize')); }"""


def assert_says(app, reason):  # noqa: F811
    """In plain sight, whatever the card and the keyboard cover."""
    expect(app.page.locator("#message")).to_have_text(reason)
    shown = seen(app, "#message")[0]
    box = app.page.locator("#message").bounding_box()
    assert shown["reachable"] and box["y"] + box["height"] < app.page.viewport_size["height"] - 330
    assert all(b["reachable"] for b in seen(app, "#name, #close"))  # to put it right, or give up


@pytest.mark.parametrize("name, reason", [("judo", "There's already an event called judo."), ("", "Give it a name first.")])
def test_you_can_see_why_an_event_wasnt_added(app, name, reason):  # noqa: F811
    app.open()
    app.page.get_by_role("button", name="Add event").tap()
    app.page.evaluate(KEYBOARD, app.page.viewport_size["height"] - 330)
    app.page.fill("#name", name)
    app.page.locator("#addIt").tap()
    assert_says(app, reason)
    app.page.fill("#name", "errand")
    app.page.keyboard.press("Tab")
    app.saves(app.page.locator("#addIt").tap)
    assert app.want("errand") and app.page.locator("#message.error").count() == 0


def test_you_can_see_why_a_length_was_refused(app):  # noqa: F811
    app.open("/desiderata")
    at(app, "18:00")
    event(app, "judo").tap()
    app.page.locator("#sentence").get_by_role("button", name="1h 30m").tap()
    app.page.evaluate(KEYBOARD, app.page.viewport_size["height"] - 330)
    app.page.fill("#typed", "a while")
    app.page.keyboard.press("Enter")
    assert_says(app, "“a while” isn't a length of time. Try 45m, 1h30m or 6d.")


def test_an_event_can_be_moved_to_another_day(app):  # noqa: F811
    app.open()
    at(app, "19:00")
    event(app, "call").tap()
    app.page.get_by_role("button", name="Move to…").tap()
    expect(app.page.locator("#ops")).to_contain_text("Tap a day")
    app.saves(lambda: tap_day(app, "Tue"))
    assert app.span("call", MON) == (f"{TUE} 19:00", f"{TUE} 20:00") and not app.entry("call", MON)["pinned"]
    assert day(app) == TUE
    tap_day(app, "Wed")  # only that once
    assert day(app) == WED and app.span("call", MON)[0] == f"{TUE} 19:00"


def test_an_added_event_can_be_moved_to_another_day(app):  # noqa: F811
    app.open(toml=WEEK + DENTIST)
    tap_day(app, "Thu")
    at(app, "17:00")
    event(app, "dentist").tap()
    app.page.get_by_role("button", name="Move to…").tap()
    app.saves(lambda: tap_day(app, "Sat"))
    assert app.span("dentist", "2026-12-17")[0] == "2026-12-19 17:00" and app.want("dentist")["fixed"]
    assert day(app) == "2026-12-19"


def test_changing_your_mind_about_moving_it_changes_nothing(app):  # noqa: F811
    app.open()
    before = app.state()
    at(app, "18:00")
    event(app, "judo").tap()
    app.page.get_by_role("button", name="Move to…").tap()
    app.page.get_by_role("button", name="Never mind").tap()
    tap_day(app, "Wed")
    assert day(app) == WED and app.state() == before


def test_the_ideal_week_says_what_a_finger_does(app):  # noqa: F811
    app.open("/desiderata")
    assert "Tap" in app.said() and "Click" not in app.said()


# ---- Sideways: there's little height, less still with Safari's own bars

@pytest.mark.parametrize("path", PAGES)
def test_sideways_most_of_the_screen_is_the_calendar(app, path):  # noqa: F811
    app.page.set_viewport_size({"width": 844, "height": 300})
    app.open(path)
    calendar = app.page.locator(".fc-scroller-liquid-absolute").bounding_box()
    assert calendar["height"] >= 220 and calendar["width"] >= 820
    assert_easy_to_tap(app, "#bar > button, #bar nav a", height=34)
    overlaps = app.page.evaluate("""() => { const seen = [...document.querySelectorAll("#bar > button, #bar nav a, .fc-toolbar button, #message")]
        .filter(e => e.checkVisibility()).map(e => e.getBoundingClientRect());
        return seen.some((a, i) => seen.some((b, j) => i < j && a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)); }""")
    assert not overlaps


def test_sideways_even_a_short_event_says_its_name(app):  # noqa: F811
    app.page.set_viewport_size({"width": 734, "height": 300})
    app.open(toml=WEEK + DENTIST)
    cut = app.page.evaluate("""() => [...document.querySelectorAll('.fc-timegrid-event .fc-event-title')].filter(e => {
        const name = e.getBoundingClientRect(), box = e.closest('.fc-event').getBoundingClientRect();
        return name.left + 20 > box.right; }).map(e => e.textContent)""")
    assert cut == []


# ---- Holding and dragging

@moving
def test_holding_an_event_and_dragging_moves_it(app):  # noqa: F811
    app.open()
    x, y = at(app, "17:30")
    app.saves(lambda: Finger(app.page).drag((x, y), (x, y + hour(app)), hold=HOLD))
    assert app.entry("judo", MON)["ideal"] == f"{MON} 17:45" and not app.entry("judo", MON)["pinned"]


@moving
@pytest.mark.parametrize("tapped_first", [False, True])
@pytest.mark.parametrize("across, down", [(0, -160), (0, 160), (30, 8)], ids=["up", "down", "sideways"])
def test_scrolling_never_moves_an_event(app, tapped_first, across, down):  # noqa: F811
    """However slowly: a finger that moves before it has been held still is scrolling."""
    app.open()
    before = app.state()
    if tapped_first:
        at(app, "17:30")
        event(app, "judo").tap()
    x, y = at(app, "17:30")
    Finger(app.page).drag((x, y), (x + across, y + down), hold=60, steps=3, pause=120)  # past HOLD in all. Chrome says nothing of the first 15 pixels: the second step passes them
    app.page.wait_for_timeout(100)
    assert app.state() == before and app.page.get_by_role("dialog").count() == 0
    if down == -160:
        assert at_now(app, "judo") < y - 60


def at_now(app, name):  # noqa: F811
    return event(app, name).bounding_box()["y"]


@moving
@pytest.mark.parametrize("edge, clock, to, choice, span", [
    ("end", "18:15", 1, "Lengthen", ("16:45", "19:15")),
    ("start", "16:45", 1, "Shift", ("17:45", "19:15")),
])
def test_a_tapped_event_has_edges_to_drag(app, edge, clock, to, choice, span):  # noqa: F811
    app.open()
    at(app, "17:30")
    event(app, "judo").tap()
    dot = event(app, "judo").locator(f".fc-event-resizer-{edge}")
    expect(dot).to_be_in_viewport()
    box = dot.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    Finger(app.page).drag((x, y), (x, y + to * hour(app)))
    expect(app.page.get_by_role("dialog")).to_be_visible()
    assert_easy_to_tap(app, "#edge button")
    app.saves(app.page.get_by_role("dialog").get_by_role("button", name=choice).tap)
    judo = app.entry("judo", MON)
    assert (judo["ideal"], judo["ideal_minutes"]) == (f"{MON} {span[0]}", clock_minutes(span[1]) - clock_minutes(span[0]))


def clock_minutes(text):
    return int(text[:2]) * 60 + int(text[3:])


@moving
def test_holding_empty_space_and_dragging_adds_an_event_there(app):  # noqa: F811
    app.open(toml=WEEK + DENTIST)
    tap_day(app, "Sat")
    x, y = at(app, "13:00")
    Finger(app.page).drag((x, y + 2), (x, y + hour(app) - 2), hold=HOLD)
    expect(app.page.locator("#card")).to_be_visible()
    app.page.fill("#name", "picnic")
    app.saves(app.page.get_by_role("button", name="Add", exact=True).tap)
    assert app.want("picnic")["when"] == ["2026-12-19 13:00"] and app.want("picnic")["minutes"] == 60


@moving
def test_a_day_of_the_ideal_week_can_be_changed_by_hand(app):  # noqa: F811
    app.open("/desiderata")
    x, y = at(app, "17:30")
    app.saves(lambda: Finger(app.page).drag((x, y), (x, y + hour(app)), hold=HOLD))
    assert app.want("judo")["when"] == ["Mon 17:45", "Tue 16:45", "Fri 16:45"]


@moving
def test_how_short_it_can_get_is_dragged_only_once_its_tapped(app):  # noqa: F811
    app.open("/desiderata")
    x, y = at(app, "17:45")  # judo is an hour and a half from 4:45pm, and can shrink to one
    finger = Finger(app.page)
    before = app.want("judo")
    finger.drag((x, y), (x, y - 100))
    assert app.want("judo") == before
    x, y = at(app, "17:45")
    event(app, "judo").tap()
    line = event(app, "judo").locator(".grip").bounding_box()
    y = line["y"] + line["height"] / 2
    app.saves(lambda: finger.drag((x, y), (x, y - hour(app) / 2)))
    assert app.want("judo")["min_minutes"] == 30
