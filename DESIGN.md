# Design

For whoever changes this next. README.md says what the app does; this says what must stay true while the code changes.

## Principles

1. **Data isn't code.** `desiderata.toml` is what you want; `live.toml` is what happened and what's planned. Rules about your week go there.
2. **You own the past, the solver owns the future.** Entries that have begun, or that you pinned, are never changed by a solve.
   Everything else is planned again after each edit, with one mechanism and no special repair code. The real clock alone draws the line
   between the two: nothing in the app can set the time.
3. **Priority is a price, not a rank.** One cost decides what moves, shrinks or is dropped (README has the formula).
4. **Nothing disappears silently.** An event is planned, or listed as not fitting.
5. **Every operation can be undone**, and a refused one changes nothing and says why.
6. **The solver is a library** (OR-Tools CP-SAT). Express new rules as constraints or costs, not as hand-written planning.
7. **Mostly you read it.** Keep the page quiet; new controls go in the box over the event they're about (`renderOps`) or in the ⋯ menu.
   `test_the_page_stays_quiet_until_you_ask` lists what's always in view. No text box takes the focus until you click it.

## The parts, and what each hands upwards

| Part | Interface | Promise | Tests |
|---|---|---|---|
| Planner (`solve.py`) | `solve(desiderata, live, now) -> entries` | No files, no clock, same input gives the same plan. Obeys every rule in `tests/plan_rules.py` | `test_plan_rules.py`, `test_solve.py` |
| Live file | `write(entries, path, now)`, read back as TOML | What's written reads back equal. People edit it by hand, so its format is public | `test_plan_rules.py` |
| Desiderata editor | `POST /api/desiderata` (`change_desiderata`) | Changes only that event's lines, and its id where another event `follows` it; comments stay | `test_desiderata_text.py` (golden diffs) |
| Preview | `POST /api/preview` | Exactly what adding would return, or the same refusal; changes nothing. The real operation runs on copies | `test_operations.py`, `test_browser.py` |
| Operations | `POST /api/edit`, `reset`, `undo`, `redo` | All or nothing. Returns the whole state. One undo step, which restores both files byte for byte | `test_operations.py`, `test_server.py` |
| State | `GET /api/state` (`view`) | Everything a page draws. Keeps the plan 14 days ahead (`extend`); that isn't an operation | `test_operations.py` |
| Phone version (`phone/app.js`) | `operate(state, path, body, { now, solver }) -> { state, status, body }` | `server.py` and `solve.py` in JavaScript, for a page without a server. Same requests, same replies, same text in both files; also `/api/files` and `/api/open`, for copies of them. No files, clock or network; the state is one JSON value, never changed in place | all the planner and API tests run on it too (`conftest.py`); `test_phone.py` compares the two |
| Phone storage (`phone/worker.js`, `page.js`) | `fetch("/api/...")`, as with the server | The pages don't know there's no server. A change is saved, with its last 100 undo steps, before it's answered; one that can't be saved isn't made. Tabs take turns | `test_phone_page.py`: every test of `test_browser.py` on the built files, then its own |
| Record (`phone/record.js`, `report.js`) | `finished(step, before, reply)`; **Report a problem** | The last 100 requests that changed something or went wrong, each with what it changed, found by comparing before and after: no operation knows about it. The steps lead back from the files as they are. A request is noted before the work, so one that never finishes shows. It never gets in a change's way, works while the planner is stuck, and leaves the phone only when you share it | `test_phone_page.py` |
| Calendar (`phone/calendar.js`, `shortcut.py`) | A `shortcuts://` link with text in it: `from@to`, then `start@end@name` for each event | Everything planned from today on, up to a year ahead. The Shortcut removes only events with its own mark in their notes, checked one by one, whatever its search found | `test_phone_page.py`; `test_shortcut.py`, on a stand-in for the Shortcuts app |
| Reading a report (`tests/explain.py`) | `explain(report) -> lines` | Says what each change moved, and why, by planning it again with the event held in place | `test_explain.py` |
| On a phone (`handheld.js`, `handheld.css`) | `view()`, `drawDays(now)`, `showEdges()`, `uncover()`; asks the page `toDay(date)` | Narrow (up to 600 px): one day, every panel at the bottom, all in reach of a thumb, and the card above the keyboard. Why a change on the card was refused is always in sight. Sideways (up to 500 px high): the week, with one row above it. Any touch screen: a finger that moves before it has been still for `HOLD` scrolls or swipes, and never changes anything. Wider pages used with a mouse are untouched by it | `test_narrow.py`, at two iPhone sizes |
| Colors (`index.html`) | `color(e)`, given out again at each render (`giveColors`) | One color per name, up to 16 names, and the same after a reload. Worked out from the names alone: no file, request or reply mentions it | `test_browser.py` |
| Offline (`phone/offline.js`) | A service worker; `build.mjs` gives it the list of files, with checksums | The app opens without a signal. An open page never gets files of two versions, and a version that isn't all there is never used | `test_phone_page.py`, on a server that goes away |
| Publishing (`check-and-publish.yml`) | A pull request; a merge into `main` | Nothing goes online unless every test passed on GitHub, also in the engine of the iPhone's Safari. What's online is what `build.mjs` makes of `main` | itself |
| Privacy (`.gitignore`, `.githooks/pre-push`) | `git push` | The repository is public: the owner's files, event names and email address never get into it | `test_public.py` |
| Page loop (`common.js`) | `run(path, body, ...)` | One operation at a time: other clicks are ignored meanwhile, card changes wait (`idle`) | `test_browser.py` |
| Card (`card.js`) | `save(name, mutate, revert)` | One change to one event, or it goes back to how it was. Shared by both pages | `test_browser.py`, golden sentences |
| Gestures (the pages) | drag, edge, draw -> one request, or none | What's drawn is what's saved | `test_browser.py` |

## What calls what

```
Box / drag / edge        index.html: edit | dropped | resized (-> shiftOrResize)
                           -> run("/api/edit") -> server.edit
Card, drag on Desiderata   save -> run("/api/desiderata") -> server.change_desiderata -> check, check_once
New event on the card      render -> askPreview -> /api/preview -> server.preview -> change_desiderata on copies -> showPreview
Start over                 startOver -> run("/api/reset") -> server.reset -> fresh
                             all: -> resolve -> solve -> write(live.toml) -> done (undo step) -> view -> state -> render
On the phone               page.js: fetch -> ask -> worker.js: answer -> app.js: operate (what server.py does above) -> saved -> reply
                             answer also notes each request before and after (record.js), which report.js reads
Undo / redo                history_ -> run -> server.step: puts the files back; nothing is re-solved
Reading, every minute      run("/api/state") -> extend (only when a day comes within reach) -> view -> render
```

`change_desiderata` solves before it writes `desiderata.toml`, so a refused change leaves the file alone.

## Decisions that look odd

- An entry's id is `name@date`: the day it was *wanted*, not the day it's planned. So a name can't have an `@`.
- `not_before` on an entry records a skip or miss, so no later solve puts the event back in that slot.
- `happened = false` means "not then": the solver may make it up. With `cancelled = true` beside it, it means "not at all".
  Everything that asks whether an event takes up time looks only at `happened`. Bringing an event back clears both.
- An event begins when you leave for it (`begun`), not at its start: planned as still to come, a change made on the way would add the whole trip
  again and push it back. If something that started earlier runs into the trip, you haven't left: that's how late work still moves
  what follows. `started` in the state means begun; whether its start has passed too only changes the words (**Do it later**, **Didn't happen**).
- Started events, pins and exact one-offs cut into events that never move: work loses only the overlapping time and stays
  in the plan. It's dropped only if one of them covers it completely. Two never-moving events still can't overlap.
- A color isn't an event's place in a list: added events leave the list once they're over, and all after them would change. A name picks by its
  letters, and takes the next free color if that one's gone, so now and then adding or deleting an event changes another's.
- What an event comes after (`follows`) is the id of one entry, so it means that day's judo and not every judo. Only one-offs have it. The
  file keeps it when the other one is cancelled or deleted: the event then goes by its own `when`, which was set to the end of the other one.
- The solver adds what comes after another event after that one (`turns`), so `ends` already says when that one is over. A circle is refused.
- The minimum gap binds the solver, not you: your own pins may be closer.
- `pinned` on an entry is about that one day: `true` keeps it where it is, `false` lets an event that never moves give way (up to `LOOSE`),
  and without it the event's own `fixed` decides. Dragging sets `wanted_start` and `wanted_end`, not a pin: a move is a wish, priced like
  any other. `that_day` applies both to an occurrence, and everything after it treats that as the event.
- Every event on the calendar is changed the same way, weekly or added: drag, edge and Pin go to `/api/edit`, which writes that day's entry
  and never `desiderata.toml`. Only its card changes that. Don't ask in the page whether an event is a one-off.
- There's only one of a one-off, so its card shows where it's wanted now (`as_moved`), though `desiderata.toml` still has the time first asked
  for. When the card changes its time or kind, all the card says is written there and the entry is forgotten.
- Start over (`fresh`) keeps what you did to one-offs still to come: the time first asked for may be past, and there's no other week.
- A one-off beyond the horizon has no entry, and is shown from `desiderata.toml`. Changing it gives it one, which the solver then keeps.
- `extend` adds new days and touches nothing else, so just looking at the page never moves anything.
- Each column runs from 6am to 6am. Use `column()` when turning a time into the date it's drawn under.
- FullCalendar is told to measure drags from the pointer, and to land on round times (`STEP`), through its internals (`common.js`), and how fingers hold and grab edges (`handheld.js`); check
  those when upgrading it.
- FullCalendar moves the red line itself, by its own timer. A sleeping phone stops that, so it has to look at the clock again when you come back:
  6.1.15 didn't, and the line stayed hours behind the rest of the page.
- On a narrow screen a new event doesn't open the priority line by itself: with the card there'd be no calendar left to see.

## Where it's fragile

- `server.S` and the undo stacks are module globals. The undo history is lost on restart.
- Everything in `solve.py` and `server.py` is also in `phone/` (`plan.js`; `app.js` and `text.js`). Change both: the tests fail until they agree.
- The pages' own JavaScript also knows the day names, the sets (`daily`, `weekdays`) and how to read lengths.
- iPhones differ from the tests' browsers around choosing files: the picker's input stays on the page while it's open (`choose` in `phone/page.js`),
  a file may not be on the device yet, and coming back can refresh the page. Whatever goes wrong there has to be said on screen.
- What goes wrong unexpectedly reaches the record only as an error nobody catches. Code that catches one and carries on should pass it to `reportError`.
- `phone/Send-Schedule.shortcut` is made from `phone/shortcut.py` on a Mac and signed by Apple, so no test can tell that it's out of date: after changing
  one, make the other, and try it on an iPhone. Apple doesn't document the format. A search of the calendar without a limited range of start dates is
  silently replaced by one for all of the next 7 days, which is why each event is checked again before it's removed.
- A file the phone version needs has to be copied by `phone/build.mjs`, through `add`: that's also the list `offline.js` keeps.
- `phone/build.mjs` rewrites a few addresses in the pages, and stops if one is no longer there.
- FullCalendar comes from a CDN: no internet, no calendar (the phone version has its own copy). The browser tests use the copy in `tests/fixtures/`.

## Where the phone version may differ

It gives the solver exactly the same problem. What's left:

- The solver has one setting of its own (`solver.js` says why).
- Between plans that cost the same, or when the solver stops at its work limit (weeks where most days conflict), it can choose another plan.
- A field it adds to `desiderata.toml` goes right below that event's lines; Python's can land below a comment that follows them.
- What it says about a mistake in a hand-edited file is worded differently.

## Changing things

- **Names in tests, comments and examples are invented.** `test_public.py` looks for the owner's, where it has their `desiderata.toml`.
- **Refactoring:** no test should need to change. If one does, it was testing the inside; move it to an interface above.
- **Changing a promise:** change the test first, and the rule in `plan_rules.py` if it's a planning rule.
- **Golden files:** run `UPDATE_GOLDEN=1 uv run pytest`, then read `git diff tests/golden` before committing. Never regenerate
  just to make a failure go away.
- **The time in tests** is set from outside the app: `conftest.set_clock`, `clocked_server.py` for the browser, the page's own clock for the phone.
- **A bug:** write the test of the right behaviour first, marked `xfail(strict=True)`; fixing it forces the marker off.
- `uv run pytest` runs everything in about a minute, four files at a time (`-n 0`: one by one). The browser tests need Chrome; the phone's need Node and, once, `npm ci --prefix phone`.
  Without them those tests are skipped on the owner's computer, and fail anywhere else (`cannot_run`): there, nobody would notice. `CHROME_PATH` says where
  Chrome is, if not in its usual place. `BROWSER=webkit` runs the phone's page tests in the engine of the iPhone's Safari, except those that move a finger: only Chrome can. `UPDATE_GOLDEN=1` records what Python does, and the phone is held to it.
