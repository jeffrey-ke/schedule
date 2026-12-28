# schedule

Re-plans what's ahead when something runs long or doesn't happen.

```
desiderata.toml ──┐
                  ├──► solve.py (OR-Tools CP-SAT) ──► live.toml (rewritten)
live.toml ────────┘
```

- **`desiderata.toml`**: what you want, as repeating rules ("judo Mon 16:45"). Each event says how
  much give it has (`slide`, `min_minutes`, `priority`, `fixed`, `before`/`after` travel, `gap`).
  See the comment at its top. Edit it when your life changes.
- **`live.toml`**: what's happening, as dated entries (`judo@2026-12-14`, `"2026-12-14 16:45"`).
  Generated. **You own the past and the solver owns the future:**
  - Something ran long: change its `end`.
  - Something didn't happen: add `happened = false`. A flexible event goes back into the pool and is
    re-placed after `now` if its `slide` allows. A fixed event stays recorded as missed.
    Add `cancelled = true` as well and a flexible event isn't made up either.
  - To keep a future entry where it is, add `pinned = true`. To let one that never moves give way that day, `pinned = false`.
  - `wanted_start` and `wanted_end` are where you dragged one: that day the solver aims for there instead of the usual time.
  - Past entries you didn't touch are assumed to have happened as planned.

There are no weeks in the solver. Time is a line, and each solve plans the next `--horizon` days
(default 14). A miss, a pin or a move belongs to one dated entry, so it never carries into another week, and
a missed event can be made up across a weekend as far as its `slide` allows. Old entries stay in
`live.toml` as the record.

## Use

In a browser:

```sh
cp phone/example.toml desiderata.toml              # once: an invented week, to make your own. Git ignores it
uv run python server.py                            # http://127.0.0.1:8000
```

The clock decides what's history and what's still to come: a red line shows the time, and nothing in the app moves it. An event has begun
once it's time to leave for it, its travel included, and from then on it stays where it is unless you say otherwise. If something that
started earlier ran into that (you made work longer), you haven't left yet, and it's planned again.

One event is always **current**: the last one that began, until the next one does. It's outlined in
red and named in the top bar. **Click** any event for what you can do with it, in a box just over it (Escape closes it).
Blue buttons plan it for another time; red ones give it up.

Each name has its own color, the same on every day. The page works it out from the name, so there's nothing to set, and nothing about it
in the files. There are 16: with more names than that, some share. Red always means current, and gray is a new event without a name.

- **Drag an edge** when it ran late, ended early or began at another time: choose whether the whole event shifts by that much, or gets shorter or longer. Escape cancels.
  If it has started, this says when it really began and ended; drag its start past now if it hasn't begun yet.
- **Didn't happen** (started) or **Do it later** (coming up, or you're on your way): the solver re-plans it, after the time it is now and never
  back into the same slot. An event that never moves can't be made up, so it only has Didn't happen or Cancel.
- **Cancel**: it's off, just that day, and isn't made up. Its time is free for other events.
- **It happened after all** (started) or **Put it back** (coming up) reverses either.
- **Now**, between the arrows, brings the current event into view.
- **Drag** an event that hasn't started to say where you want it that day. The solver aims for there, but it can still shift, shorten or
  drop it for something more important, right away if the spot is taken. Drag the current event if it began at another time, or hasn't
  begun yet. What you drag, an edge too, lands on a multiple of 5 minutes, also if it was at 3:07.
- **Pin** (📌 in its corner) keeps an event exactly where it is, whatever else needs the time, and wherever you then drag it. To put one
  where something more important already is, pin it first. **Unpin** lets it move again.
  - An event that never moves starts out pinned, shown by a small gray pin. **Unpin** it for one day, and that day it can move up to 3
    hours either way, at its full length, and only for something pinned or already happening. Its other days stay pinned.
- **Edit** opens its card: name, time, length, priority and travel. For a weekly event that changes every week, and the card says so.
  To change only one day, drag it or pin it.
- **+** adds an event: something that happens once. Drag over empty space does the same, with the time filled in.
  Until you press **Add**, the calendar shows the plan as it would be: the new event dashed where it would land, and
  whatever it moves or shortens outlined with dashes in its new place. The card says the same in words, and follows every change you
  make to it. If it lands on a later day than you asked for, the card says how long the longest free stretch until then is, and whether
  letting it shrink would bring it forward. If the event can move, the priority line is there too, so you can see what it ranks above. Nothing is saved; Escape or **Discard** drops it.
  - **Exactly then**: it never moves and nothing can push it. Movable events make room. An event that never moves
    keeps the rest of its time (a dentist during work doesn't cancel work); it's dropped only if it's fully covered.
  - **As near as possible** to a time (**Now** means as soon as possible): the solver finds the place, weighing the priority
    you give it against everything else's, up to 7 days away unless you change that.
  - **After…** another event on the schedule, weekly or added: as soon as possible once that one is over, counting the travel of both. Use this
    when the order matters. Two events that are both wanted as soon as possible go in the cheapest order, so a short one can cut in before a long
    one that matters more. It follows the other one when that runs long, moves or is done later, and that one isn't put off for it. If the solver
    finds no room for the other one, there's none for it either. If you cancel or delete the other one, it stays near the time it had. Drag it, or
    give it a time, and it goes by that instead.
  - From then on it's like any other event: the same box, and dragging or pinning it is written in `live.toml`. (One that didn't fit
    opens its card right away.) There's only one of it, so its card shows the time you dragged it to. Changing its time, or whether
    it's exactly then, on the card plans it afresh, so pin it again if it was pinned.
  - It's an `[[event]]` in `desiderata.toml` whose `when` is a date (`["2026-12-15 14:00"]`): the time you first asked for, or last set
    on its card. `follows = "judo@2026-12-14"` beside it is what it comes after. Once it's over its name can be used again.
- **Priorities** (in ⋯) shows or hides the priority line: every event at its priority, and the ones that never move beside it. Click one to go to
  its next time. Click anywhere else, or press Escape, to hide it.
- **Undo / Redo** (⌘Z / ⇧⌘Z; Redo is in ⋯) cover all of the above and Start over. The history lasts until the server
  stops. Undoing restores `live.toml` as it was before the operation.
- **Start over** (in ⋯): plan your usual week again, from this morning. What you moved or pinned goes back, except events you added
  that are still to come: they stay where you put them. The old file is also kept as `live.bak.toml`.

While a re-plan runs, the buttons are greyed out and further edits are ignored.
The top bar also says what the last operation moved, and lists anything that couldn't fit.
Hatched areas are travel time. Each edit writes `live.toml` and re-solves, exactly as editing the file
by hand would.

### Editing the desiderata

The **Desiderata** page (in ⋯) shows your ideal week. Blue is priority (darker is higher), gray never moves.

- Columns run from 6am to 6am, so 1am on Tuesday is at the bottom of Monday. The schedule does the same.
- **Drag** an event to change its time, or its top or bottom edge to shift it or change its length. An event written as
  `daily`, `weekdays` or `weekend` moves on all its days together. Length is shared by all of an event's days.
- **Drag the dashed line** inside an event to set how short it can get. The striped part is what can be cut.
- **Click** an event for a card that describes it in a sentence. Click any underlined value to change it: pick an answer, or click the box to type one. The yellow band shows how far that one can move.
- **Drag over empty space** to add an event. Click the box at the top of its card to name it; it's saved once you do.
- **A red outline** marks events that want the same time, counting travel. That's allowed: the schedule moves, shortens
  or drops one of them. Hover to see what it clashes with.

Each change edits only that event's lines in `desiderata.toml` (your comments stay; a new name or date is also filled in where another event
`follows` it), re-plans everything
that's still to come, and can be undone. If you've edited the file by hand since a change, undoing that change
is refused so your edit isn't lost.

From the command line:

```sh
uv run python solve.py desiderata.toml live.toml --now "2026-12-14 00:00"  # start
# ...edit live.toml...
uv run python solve.py desiderata.toml live.toml                          # re-plan from the current time
uv run python render.py live.toml 2026-12-14 7 16:00 22:00                # draw 7 days, 4 PM to 10 PM
uv run pytest                                                            # tests; see DESIGN.md
```

## How the solver works (`solve.py: solve`)

Time is integer minutes of local wall-clock time. Each flexible occurrence gets three variables:
`start` (bounded by its slide and by `now`), `dur` (between `min_minutes` and `minutes`) and `on`
(dropped or not). There is one hard rule, `add_no_overlap`, over every footprint (the event plus
its travel). Everything else is cost, minimized:

    priority x (minutes moved + 2 x minutes shortened + 20000 x dropped)  +  minutes moved from the last plan

For an event that comes after another there's a second hard rule: it starts once that one is over, and is dropped if that one is. Its "minutes
moved" count from when that one should have been over, and only if it's later. Instead of the minutes from the last plan, it costs the
minutes it waits after that one. So it's never worth moving the other one just to do this sooner, unless something is in the way of both.

Past facts only block time after `now`, so the log never has to be consistent with itself. Fixed
events are droppable at a very high cost, so a clash never fails the solve. What you decided (late work, a pin, an exact
one-off) may overlap one: it keeps the rest of its time, and is dropped only if it's covered completely. The solver runs single-threaded so the same inputs and `now` give the
same plan. It stops after a fixed amount of work (up to about 9 s, only reached when most days conflict)
and uses the best plan so far. A later `now` brings new days into view at the far edge, which can nudge plans there.

## The phone version (`phone/`)

The same pages with nothing behind them: the planner runs inside the page, with OR-Tools compiled for it, and the schedule is kept in
the browser that opens it, with its last 100 undo steps. Nothing is sent anywhere.

```sh
npm ci --prefix phone                 # once: gets what it needs
node phone/build.mjs                  # puts it all in phone/dist, a folder any web server can show. It has none of your data
```

- The first time, **Open my files** (`desiderata.toml`, and `live.toml` if you have one) or **Try an example week**. If a file can't be opened, it says which
  one and why.
- **Save a copy** (in ⋯) saves both files elsewhere, such as in Files. Deleting the page's data deletes the schedule, so keep a copy.
- **Open a copy** replaces what's there with files you saved; undo brings it back. Rules alone are planned from now.
- **Send to Calendar** (in ⋯) puts what's planned from today on in the iPhone's Calendar app, so its widget and StandBy can show it. It says how to set it
  up the first time: a Shortcut does the work, as a web page can't. Sending again replaces what was sent for today and later; earlier days stay as a
  record, and events you put in the calendar yourself are never touched. It doesn't follow by itself: send again after changes. Nothing comes back
  the other way.
- **Report a problem** (in ⋯) is for when something moved that shouldn't have, or looks wrong. Say what you expected, then share or copy the file it makes
  and give it to Claude in a chat. It has your schedule and your last 100 changes in it, so never put it in a GitHub issue: those are public. The phone keeps
  that record by itself, sends it nowhere, and nothing is made until you ask.
- **Held upright** it shows one day. Tap a day, or swipe to the next one; swipe the row of days for another week. **Now** goes back to the
  current event. Turned sideways it shows the week.
- **Tap** an event for what you can do with it, and for handles on its edges to drag. **Hold** an event, or empty space, then drag to move
  it or add one. Moving your finger without holding first only scrolls.
- **Move to…**, then a tap on a day, asks for that day instead, at the same time.
- **On the Home Screen**: in Safari, Share, then Add to Home Screen. It's called Schedule and opens without Safari's bars. It starts empty there, because
  its storage is separate from Safari's: save a copy in Safari first, and open it there.
- **Without a signal** it opens and plans as usual, once it's been opened with one. A new version is fetched while you use the old one,
  and is there the next time you open it after closing it. Your schedule stays as it is. This needs an address with a certificate the phone trusts.
- It isn't in step with the Mac version: a change in one doesn't reach the other, except by a copy.

It's published at https://jeffrey-ke.github.io/schedule/: each change merged into `main` is tested, built and put there by GitHub
(`.github/workflows/check-and-publish.yml`).

To read a report: `uv run python tests/explain.py "schedule report 2026-12-14.txt"`. It lists each change, what it moved, and why: the rule that kept an
event from staying where it was, or what staying would have cost.

An iPhone needs it at an `https` address: at a plain `http` one, iOS 27 runs the planner about 30 times slower.

## Known gaps

- Costs are linear in minutes: moving a day costs the same as 1,440 one-minute nudges, which pulls
  a missed event toward the earliest free slot (a missed Friday judo lands at 8:15 Saturday). The
  weights probably need tuning.
- Travel pads are fixed per event (judo always assumes a commute home afterward).
- `live.toml` grows forever. The solver ignores old entries, but the file could be split into a
  plan and an append-only journal.
- Local wall-clock time, no time zones: daylight-saving nights are off by an hour, which doesn't
  matter while you sleep through them.
- Two events that never move and overlap can't both happen: one is dropped and listed under "Couldn't fit".
