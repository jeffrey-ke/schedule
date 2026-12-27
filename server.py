"""A local web front end for the solver.

    uv run python server.py                         # http://127.0.0.1:8000, now = the current time
    uv run python server.py --now "2026-12-14 16:00"

Now is the real clock, read at each request, unless you set a simulated time (with --now or from
the page) to play out a day. A simulated time stays where you put it.
Every edit writes live.toml and re-solves, the same as editing the file and running solve.py.
The /desiderata page edits desiderata.toml the same way: change the file, then re-solve.
"""
import argparse, pathlib, re, shutil, tempfile, threading, tomllib
from datetime import date, datetime, timedelta
from typing import Annotated, Optional

import tomlkit
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field

from solve import clock, expand, fmt, kept, normalize, solve, that_day, turns, write

ROOT = pathlib.Path(__file__).parent
app = FastAPI()
app.mount("/static", StaticFiles(directory=ROOT / "static"))
lock = threading.RLock()  # preview holds it while it runs another operation
S = {"desiderata": ROOT / "desiderata.toml", "live": ROOT / "live.toml", "simulated": None, "report": []}
undo_stack, redo_stack = [], []  # (what was done, everything it could have changed), newest last


def current_now():
    """The simulated time if one is set, else the real clock."""
    return S["simulated"] if S["simulated"] is not None else clock(datetime.now().strftime("%Y-%m-%d %H:%M"))


def snapshot():
    return {"text": S["live"].read_text() if S["live"].exists() else "", "simulated": S["simulated"], "report": S["report"]}


def done(label, before, desiderata=None):
    """Record a finished operation so it can be undone. One that changed nothing isn't recorded.
    `desiderata`: the file's (new text, old text), if the operation changed it."""
    if desiderata:
        before["desiderata"] = desiderata
    if desiderata or any(before[k] != v for k, v in snapshot().items() if k != "report"):
        undo_stack.append((label, before))
        redo_stack.clear()
    return view(current_now())


def step(source, target):
    """Undo or redo: swap the current state for the one on top of `source`. Nothing is re-solved."""
    if not source:
        raise HTTPException(400, "Nothing to undo." if source is undo_stack else "Nothing to redo.")
    label, state = source[-1]
    here = snapshot()
    if "desiderata" in state:  # only operations that changed the file touch it, so a hand edit is never lost
        expected, restore = state["desiderata"]
        if S["desiderata"].read_text() != expected:
            raise HTTPException(409, f"desiderata.toml was edited outside the app after “{label}”, so that can't be reversed here.")
        S["desiderata"].write_text(restore)
        here["desiderata"] = (restore, expected)
    source.pop()
    target.append((label, here))
    S["live"].write_text(state["text"])
    S.update(simulated=state["simulated"], report=state["report"])
    return view(current_now())


def read_desiderata():
    """It's edited by hand too, so say what's wrong with it."""
    try:
        desiderata = tomllib.loads(S["desiderata"].read_text())
        if odd := [e["name"] for e in desiderata["event"] if "@" in e["name"]]:
            raise ValueError(f"“{odd[0]}”: a name can't have an @")
        expand(desiderata, date(2000, 1, 3), date(2000, 1, 9))  # any week
        turns(desiderata)
        return desiderata
    except KeyError as e:
        raise HTTPException(400, f"desiderata.toml can't be used: {e} is missing or isn't something it knows.")
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(400, f"desiderata.toml can't be used: {e}.")


def read_live():
    try:
        return tomllib.loads(S["live"].read_text()).get("entry", []) if S["live"].exists() else []
    except tomllib.TOMLDecodeError as e:
        raise HTTPException(400, f"live.toml can't be read: {e}.")


def resolve(live, now, desiderata=None):
    """Solve from now and write live.toml."""
    report = []
    try:
        entries = solve(desiderata or read_desiderata(), live, now, log=lambda line: report.append(line.strip()))
    except SystemExit as e:
        raise HTTPException(409, str(e))
    write(entries, S["live"], now)
    S["report"] = report


def fresh():
    """Plan the usual week again, from midnight, so what already started today is there too. One-offs still to come only
    ever get one chance, so they're kept, with where you moved or pinned them, and planned from now on."""
    now, live, pending = current_now(), read_live(), []
    for e in map(normalize, read_desiderata()["event"]):
        if not e["once"] or over(e, live, now):
            continue
        was = entry_of(e, live)
        yours = {k: was[k] for k in ("wanted_start", "wanted_end", "pinned") if k in was}
        if not yours and (e["fixed"] or not was and clock(e["when"][0]) > now + 14 * 1440):
            continue  # its place is in the desiderata
        if was.get("pinned") and kept(was, now):
            pending.append(was)
        elif kept(was, now):  # under way
            pending.append(dict(was, not_before=fmt(clock(was["start"]) - e["before"])))
        else:
            pending.append({"id": id_of(e), "unplaced": True, "not_before": max(was.get("not_before", ""), fmt(now)), **yours})
    resolve(pending, now - now % 1440)


def extend(now):
    """Days pass without edits: plan the ones that have come within reach, leaving what's planned as it is. This isn't an operation."""
    live, desiderata = read_live(), read_desiderata()
    known = {e["id"] for e in live}
    day = date.fromisoformat(fmt(now)[:10])
    if all(o["id"] in known for o in expand(desiderata, day, day + timedelta(days=14)) if now < o["ideal"] <= now + 14 * 1440):
        return
    settled = [dict(e, pinned=True) if "start" in e and e.get("happened", True) else e for e in live]
    write(live + [e for e in solve(desiderata, settled, now, log=lambda line: None) if e["id"] not in known], S["live"], now)


def wants(desiderata, live=()):
    """The desiderata as the page sees them: every field filled in, durations in minutes, one-offs where they're wanted now."""
    return [{"name": e["name"], "when": e["when"], "minutes": e["dur"], "min_minutes": e["min"], "slide": e["slide"],
             "priority": None if e["fixed"] else e["prio"], "fixed": e["fixed"], "before": e["before"],
             "after": e["after"], "gap": e["gap"], "once": e["once"], "follows": e["follows"]} for e in (as_moved(normalize(ev), live) for ev in desiderata["event"])]


def id_of(e):  # of a one-off (normalized)
    return f"{e['name']}@{e['when'][0][:10]}"


def entry_of(e, live):
    return next((x for x in live if x["id"] == id_of(e)), {})


def as_moved(e, live):
    """An event (normalized) as its card shows it. There's only one of a one-off, so that's when and how long it's wanted now."""
    entry = entry_of(e, live) if e["once"] else {}
    if "wanted_start" not in entry:
        return e
    o = that_day(dict(e, fixed=False), entry)
    return dict(e, when=[entry["wanted_start"]], dur=o["dur"], min=o["min"], follows=None)


def over(e, live, now):
    """Whether a one-off (normalized) is done with: it happened, it was cancelled, or there's no time left where it could."""
    entry = entry_of(e, live)
    e = that_day(dict(e, ideal=clock(e["when"][0])), entry)
    if "start" in entry and entry.get("happened", True):
        return clock(entry["end"]) <= now
    if entry.get("cancelled"):
        return True
    return e["ideal"] + e["slide"] + e["dur"] <= now


def upcoming(desiderata, live, now):
    """The desiderata without the one-offs that are over."""
    return {"event": [ev for ev in desiderata["event"] if not (normalize(ev)["once"] and over(normalize(ev), live, now))]}


def view(now):
    live, desiderata = read_live(), read_desiderata()
    days = [e["id"].split("@")[1] for e in live]
    ideal = {o["id"]: o for o in expand(desiderata, date.fromisoformat(min(days)),
                                        date.fromisoformat(max(days)))} if days else {}
    entries = []
    for e in live:
        o = that_day(ideal[e["id"]], e) if e["id"] in ideal else None
        item = {"id": e["id"], "name": e["id"].split("@")[0], "happened": e.get("happened", True),
                "pinned": e.get("pinned", False), "fixed": bool(o and o["fixed"])}  # fixed: that day; one can be unpinned
        if "start" in e:
            s, t = clock(e["start"]), clock(e["end"])
            item.update(start=e["start"], end=e["end"], started=s <= now,
                        before=o["before"] if o else 0, after=o["after"] if o else 0)
            if o:
                item.update(ideal=fmt(o["ideal"]), ideal_minutes=o["dur"], changed=(s, t - s) != (o["ideal"], o["dur"]))
        entries.append(item)
    current = upcoming(desiderata, live, now)
    planned = {e["id"] for e in live}
    for e in map(normalize, current["event"]):  # one-offs further ahead than the solver plans: show them where they're wanted
        if e["once"] and clock(e["when"][0]) > now and (id := id_of(e)) not in planned:
            entries.append({"id": id, "name": e["name"], "happened": True, "pinned": False, "fixed": e["fixed"], "started": False,
                            "start": e["when"][0], "end": fmt(clock(e["when"][0]) + e["dur"]), "before": e["before"],
                            "after": e["after"], "changed": False, "unplanned": True})
    return {"now": fmt(now), "simulated": S["simulated"] is not None, "entries": entries, "report": S["report"],
            "desiderata": wants(current, live),
            "undo": undo_stack[-1][0] if undo_stack else None, "redo": redo_stack[-1][0] if redo_stack else None}


def check_time(text):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", text):
        raise ValueError
    clock(text)  # there may be no such day
    return text


Time = Annotated[str, AfterValidator(check_time)]  # "2026-12-14 16:45"


class Edit(BaseModel):
    id: str
    start: Optional[Time] = None     # where a future entry is wanted instead, or when a started one really began
    end: Optional[Time] = None       # with start: its new end; alone: when a started entry ends or ended
    happened: Optional[bool] = None  # false: it didn't happen, or do it later if it's coming up; true: it did, or it's on again
    cancelled: Optional[bool] = None  # true: it's off, and isn't made up; "happened": true reverses it
    pinned: Optional[bool] = None    # true: it stays where it is, whatever else needs the time; false: the solver may move it


def check_name(name):
    if "@" in name or not name.isprintable():
        raise ValueError
    return name


class Want(BaseModel):
    """One [[event]] of desiderata.toml, durations in minutes. An id is name@date, so a name can't have an @."""
    name: Annotated[str, AfterValidator(check_name)] = Field(min_length=1, max_length=40)
    when: list[str] = Field(min_length=1)
    minutes: int = Field(ge=5, le=1440)
    min_minutes: int = Field(ge=5)
    slide: int = Field(ge=0, le=14 * 1440)
    priority: Optional[int] = Field(ge=1, le=100)
    fixed: bool
    before: int = Field(ge=0, le=1440)
    after: int = Field(ge=0, le=1440)
    gap: int = Field(ge=0, le=14 * 1440)
    follows: Optional[str] = None  # the id of what it comes after, as soon as possible; `when` is then worked out from that


class Change(BaseModel):
    name: Optional[str] = None    # which event; null: add a new one
    event: Optional[Want] = None  # what it should become; null: delete it


class Now(BaseModel):
    now: Optional[Time] = None  # null: back to the real clock


LIMITS = {
    "name": "A name needs 1 to 40 characters, without @, line breaks or special spaces.",
    "minutes": "A length must be between 5 minutes and 1 day.",
    "min_minutes": "The shortest length must be at least 5 minutes.",
    "slide": "It can move at most 14 days.",
    "gap": "The time between sessions can be at most 14 days.",
    "before": "Travel time can be at most 1 day.",
    "after": "Travel time can be at most 1 day.",
    "priority": "A priority is a number from 1 to 100.",
    "when": "It needs at least one time.",
    **dict.fromkeys(["start", "end", "now"], "A time must look like “2026-12-15 14:00”."),
}


@app.exception_handler(RequestValidationError)
def refuse(request, error):
    """In words the page can show."""
    field = next((x for x in reversed(error.errors()[0]["loc"]) if x in LIMITS), None)
    return JSONResponse({"detail": LIMITS.get(field, "That request can't be understood.")}, 400)


@app.get("/")
def page():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/desiderata")
def desiderata_page():
    return FileResponse(ROOT / "static" / "desiderata.html")


@app.middleware("http")
async def always_revalidate(request, call_next):  # so a changed page or script shows up on reload
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/state")
def get_state():
    with lock:
        extend(current_now())
        return view(current_now())


@app.post("/api/edit")
def edit(req: Edit):
    with lock:
        live, now, before = read_live(), current_now(), snapshot()
        name = req.id.split("@")[0]
        e = next((x for x in live if x["id"] == req.id), None)
        if e is None:  # a one-off further ahead than the solver plans has no entry until you change it
            e = next(({k: x[k] for k in ("id", "start", "end")} for x in view(now)["entries"] if x["id"] == req.id), None)
            live += [e] if e else []
        if e is None or "start" not in e:
            raise HTTPException(404, f"{req.id} isn't on the schedule")
        started = clock(e["start"]) <= now
        if req.start is not None:
            if not started and clock(req.start) < now:
                raise HTTPException(400, "Can't move something into the past.")
            if clock(req.end or e["end"]) <= clock(req.start):
                raise HTTPException(400, "It can't end before it starts.")
            e.update(start=req.start, end=req.end or e["end"])
            for k in ("happened", "cancelled"):  # one that was off is on again
                e.pop(k, None)
            if clock(req.start) > now:  # maybe it was thought to have started, but hasn't yet
                e.update(wanted_start=e["start"], wanted_end=e["end"])
                if never_moves(name) and e.get("pinned") is not False:
                    e["pinned"] = True  # what's pinned stays pinned where it's put
            label = f"{name} starts later" if started and clock(req.start) > now else f"{name} began at another time" if started else f"move {name}"
        elif req.end is not None:
            if not started:
                raise HTTPException(400, "It hasn't started yet: drag it to move it instead.")
            if clock(req.end) <= clock(e["start"]):
                raise HTTPException(400, "It can't end before it starts.")
            change = clock(req.end) - clock(e["end"])
            label = f"{name} {'+' if change >= 0 else '−'}{abs(change)} min"
            e["end"] = req.end
        elif req.cancelled:
            e.update(happened=False, cancelled=True)
            label = f"cancel {name}"
        elif req.happened is False:  # didn't happen, or (coming up) do it later
            e["happened"] = False
            e.pop("cancelled", None)
            label = f"{name} didn't happen" if started else f"do {name} later"
        elif req.happened is True:
            for k in ("happened", "cancelled"):
                e.pop(k, None)
            label = f"{name} happened" if started else f"put {name} back"
        elif req.pinned is not None:
            e["pinned"] = req.pinned
            if not req.pinned and not never_moves(name):
                del e["pinned"]  # it isn't on other days either
            label = f"{'pin' if req.pinned else 'unpin'} {name}"
        else:
            raise HTTPException(400, "Nothing to change.")
        resolve(live, now)
        return done(label, before)


def never_moves(name):  # unless it's unpinned that day
    return any(e["fixed"] for e in map(normalize, read_desiderata()["event"]) if e["name"] == name)


def duration(m):  # 90 -> "1h30m"
    parts = ((m // 1440, "d"), (m % 1440 // 60, "h"), (m % 60, "m"))
    return "".join(f"{n}{unit}" for n, unit in parts if n) or "0m"


def to_toml(w):
    """The fields to write for an event. What's at its default, or means nothing for a fixed event, is left out."""
    fields = {"name": w.name, "when": w.when, "minutes": duration(w.minutes)}
    if w.fixed:
        fields["fixed"] = True
    else:
        fields["priority"] = w.priority
        if w.min_minutes < w.minutes:
            fields["min_minutes"] = duration(w.min_minutes)
        fields.update({k: duration(getattr(w, k)) for k in ("slide", "gap") if getattr(w, k)})
        if w.follows:
            fields["follows"] = w.follows
    fields.update({k: duration(getattr(w, k)) for k in ("before", "after") if getattr(w, k)})
    return fields


def check_once(w, old, live, now):
    """A one-off is at one date and time, not yet past. As near as possible to a past time means as soon as possible.
    One that comes after another is wanted when that one is over."""
    try:
        at = clock(w.when[0])
    except ValueError:
        raise HTTPException(400, "The date and time must look like “2026-12-15 14:00”.")
    if old and (old["when"], old["fixed"], old["follows"]) == (w.when, w.fixed, w.follows):
        return
    if w.follows:
        first = next((e for e in view(now)["entries"] if e["id"] == w.follows and e["happened"] and "start" in e), None)
        if first is None:
            raise HTTPException(400, f"{w.follows.split('@')[0]} isn't on the schedule, so nothing can come after it.")
        at = clock(first["end"]) + first["after"] + w.before
        w.when = [fmt(at)]
    if at < now:
        if w.fixed:
            raise HTTPException(400, "That time has already passed.")
        w.when = [fmt(now)]
    id = f"{w.name}@{w.when[0][:10]}"
    if any(e["id"] == id and "start" in e and clock(e["start"]) <= now for e in live):
        raise HTTPException(400, f"There was already a {w.name} that day. Give this one another name.")


def check(w, others):
    if w.name in others:
        raise HTTPException(400, f"There's already an event called {w.name}.")
    if not w.fixed and w.priority is None:
        raise HTTPException(400, "An event that can move needs a priority.")
    if w.min_minutes > w.minutes:
        raise HTTPException(400, "Its shortest length can't be more than its length.")
    if len(w.when) == 1 and re.fullmatch(r"\d{4}-\d\d-\d\d ([01]\d|2[0-3]):[0-5]\d", w.when[0]):
        return  # a one-off: check_once
    if w.follows:
        raise HTTPException(400, "Only something that happens once can come after another event.")
    if not all(re.fullmatch(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun|daily|weekdays|weekend) ([01]\d|2[0-3]):[0-5]\d", x) for x in w.when):
        raise HTTPException(400, "Each time must look like “Mon 16:45”.")
    try:
        expand({"event": [to_toml(w)]}, date(2000, 1, 3), date(2000, 1, 9))
    except ValueError:
        raise HTTPException(400, f"{w.name} can only be on a day once. For a second one, add an event with another name.")


WORDS = {"minutes": "length", "min_minutes": "shortest", "slide": "can move", "priority": "priority", "before": "travel before",
         "after": "travel after", "gap": "time apart"}


@app.post("/api/desiderata")
def change_desiderata(req: Change):
    """Add, change or delete one event in desiderata.toml, leaving the rest of the file (and its comments) as
    it is, then re-plan. Nothing is written unless the solve succeeds."""
    with lock:
        now, before, live = current_now(), snapshot(), read_live()
        read_desiderata()  # refuses a file that can't be used
        old_text = text = S["desiderata"].read_text()
        events = tomlkit.parse(text)["event"]
        if req.name is None and req.event:  # the name of a one-off that's over can be used again; live.toml keeps its record
            for i, e in enumerate(events):
                if e["name"] == req.event.name and normalize(e.unwrap())["once"] and over(normalize(e.unwrap()), live, now):
                    text = without(text, i)
                    break
        doc = tomlkit.parse(text)
        events = doc["event"]
        names = [e["name"] for e in events]
        if req.name is not None and req.name not in names:
            raise HTTPException(404, f"There's no event called {req.name}.")
        if req.event is None:
            if req.name is None or len(names) == 1:
                raise HTTPException(400, "Nothing to delete." if req.name is None else "Keep at least one event.")
            text = without(text, names.index(req.name))
            live = [e for e in live if e["id"].split("@")[0] != req.name or ("start" in e and clock(e["start"]) <= now)]
            label = f"delete {req.name}"
        else:
            check(req.event, set(names) - {req.name})
            this = {"event": [events[names.index(req.name)].unwrap()]} if req.name is not None else None
            old = shown = wants(this, live)[0] if this else None  # as its card showed it
            if req.event.when[0][0].isdigit():
                check_once(req.event, shown, live, now)
                mine = entry_of(normalize(this["event"][0]), live) if this else {}
                if shown and (shown["when"], shown["fixed"], shown["follows"]) != (req.event.when, req.event.fixed, req.event.follows):
                    # wanted at another time: forget where it was planned or moved to, and write down all the card says
                    live = [e for e in live if e["id"].split("@")[0] != req.name or ("start" in e and clock(e["start"]) <= now)]
                    old = wants(this)[0]
                elif shown and shown["minutes"] != req.event.minutes and not ("start" in mine and clock(mine["start"]) <= now):
                    for a, b in (("start", "end"), ("wanted_start", "wanted_end")):  # it may be pinned, or its length its own
                        if a in mine:
                            mine[b] = fmt(clock(mine[a]) + req.event.minutes)
            fields = to_toml(req.event)
            if req.name is None:
                table = tomlkit.table()
                table.update(fields)
                text = text.rstrip("\n") + "\n\n[[event]]\n" + table.as_string()
                label = f"add {req.event.name}"
            else:
                table = events[names.index(req.name)]
                new = wants({"event": [fields]})[0]
                changed = [k for k in new if new[k] != old[k]]
                for k in changed:
                    if k == "when" and len(old[k]) == len(new[k]):  # line by line: comments beside the others stay
                        for i, line in enumerate(new[k]):
                            if line != old[k][i]:
                                table[k][i] = line
                    elif k in fields:
                        table[k] = fields[k]
                if "fixed" in changed or "min_minutes" in changed:  # both change which other fields apply
                    changed = list(dict.fromkeys(changed + ["min_minutes", "slide", "priority", "gap"]))
                for k in changed:
                    if k not in fields and k in table:
                        del table[k]
                for e in events:  # what comes after it knows it by its id, so by its name and, if it's a one-off, its date
                    first, _, day = e.get("follows", "").rpartition("@")
                    if first == old["name"] and (not old["once"] or day == old["when"][0][:10]):
                        id = f"{new['name']}@{new['when'][0][:10] if new['once'] else day}"
                        if id != e["follows"]:
                            e["follows"] = id
                text = tomlkit.dumps(doc)
                if new["name"] != old["name"]:  # same event, new name: its log and pins go with it
                    taken = {e["id"] for e in live}
                    for e in live:
                        name, day = e["id"].split("@")
                        if name == old["name"]:
                            if f"{new['name']}@{day}" in taken:
                                raise HTTPException(400, f"There was another {new['name']} on {day}. Give this one another name.")
                            e["id"] = f"{new['name']}@{day}"
                label = f"{new['name']}: " + describe(shown, new)
        if text == old_text and live == read_live():
            return view(now)
        desiderata = tomllib.loads(text)
        try:
            turns(desiderata)
        except ValueError:
            raise HTTPException(400, f"{req.event.follows.split('@')[0]} already comes after {req.event.name}.")
        resolve(live, now, desiderata)
        S["desiderata"].write_text(text)
        return done(label, before, (text, old_text))


@app.post("/api/preview")
def preview(req: Change):
    """What change_desiderata would return, without doing it. It's the same code, run on copies of the files, so the two can't differ."""
    with lock, tempfile.TemporaryDirectory() as folder:
        real, undo, redo = dict(S), undo_stack[:], redo_stack[:]
        try:
            for key in ("desiderata", "live"):
                S[key] = pathlib.Path(folder) / real[key].name
                if real[key].exists():
                    shutil.copy(real[key], S[key])
            return change_desiderata(req)
        finally:
            S.update(real)
            undo_stack[:], redo_stack[:] = undo, redo


def without(text, i):
    """The file without its event number i. Comments after an event's last line belong to what follows."""
    lines = text.splitlines(keepends=True)
    heads = [n for n, line in enumerate(lines) if re.match(r"\s*\[\[\s*event\s*\]\]", line)] + [len(lines)]
    start, end = heads[i], heads[i + 1]
    while not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#"):
        end -= 1
    while end < len(lines) and not lines[end].strip():
        end += 1
    return "".join(lines[:start] + lines[end:])


def describe(old, new):  # "priority 60 → 80, length 1h → 1h30m"
    said = []
    if new["name"] != old["name"]:
        said.append(f"renamed from {old['name']}")
    if new["follows"] and new["follows"] != old["follows"]:
        said.append(f"after {new['follows'].split('@')[0]}")
    elif new["when"] != old["when"]:
        said.append("new time")
    if new["fixed"] != old["fixed"]:
        said.append("never moves" if new["fixed"] else "can move now")
    for k, word in WORDS.items():
        if new[k] != old[k] and new["fixed"] == old["fixed"] and not (
                k == "min_minutes" and old[k] == old["minutes"] and new[k] == new["minutes"]):
            a, b = (old[k], new[k]) if k == "priority" else (duration(old[k]), duration(new[k]))
            said.append(f"{word} {a} → {b}")
    return ", ".join(said) or "tidied"


@app.post("/api/now")
def set_now(req: Now):
    """Only moves the line, and plans the days that come within reach. Time passing changes nothing the solver cares about: what slips into
    the past is assumed to have gone as planned, which is what the plan says. The next edit
    re-plans from the new now."""
    with lock:
        before = snapshot()
        S["simulated"] = clock(req.now) if req.now else None
        extend(current_now())
        return done("change current event" if req.now else "follow the clock", before)


@app.post("/api/undo")
def undo():
    with lock:
        return step(undo_stack, redo_stack)


@app.post("/api/redo")
def redo():
    with lock:
        return step(redo_stack, undo_stack)


@app.post("/api/reset")
def reset():
    """Start over from the desiderata. The old live file is kept as live.bak.toml."""
    with lock:
        before = snapshot()
        if S["live"].exists():
            shutil.copy(S["live"], S["live"].with_suffix(".bak.toml"))
        fresh()
        return done("start over", before)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--desiderata", default=str(S["desiderata"]))
    p.add_argument("--live", default=str(S["live"]))
    p.add_argument("--now", help='e.g. "2026-12-14 16:00"; default: the current time')
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    S["desiderata"], S["live"] = pathlib.Path(a.desiderata), pathlib.Path(a.live)
    S["simulated"] = clock(a.now) if a.now else None
    if not S["live"].exists():
        fresh()
    uvicorn.run(app, host="127.0.0.1", port=a.port)
