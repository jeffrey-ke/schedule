# Plan: the schedule on the iPhone

The goal: the same schedule, planner included, running entirely on the phone with no server. A web page first; an iPhone app
later only if alerts or a widget are missed. The phone becomes the only place the schedule is edited, so nothing is kept in step with the Mac.

README.md says how to use it and DESIGN.md what must stay true. This says what was done, in order, and what's next.

| Step | | |
|---|---|---|
| 1 | Try the solver on the phone | done 2026-12-25 |
| 2 | The planner in the page | done 2026-12-25 |
| 3 | The schedule kept on the phone | done 2026-12-26 |
| 4 | Comfortable on a phone | done 2026-12-26 |
| 5 | On the Home Screen, without a signal | **now** |
| 6 | A week of real use, then decide on an app | |

## Done

**1. Try the solver on the phone.** A test page with invented weeks, opened on the iPhone.
- Ordinary weeks took 0.08–0.16 s, a crowded one 5.2 s, two extreme ones 1.6 and 4.8 s. (Before the solver setting of step 3.)
- Over plain `http` the same weeks took 2.5 s to 200 s: iOS 27 slows such pages down on purpose. So it has to be served over `https`.

**2. The planner in the page.** `solve.py` and `server.py` in JavaScript (`plan.js`, `solver.js`, `text.js`, `app.js`).
- Every planner and API test runs on both versions. Both give the solver exactly the same problem.
- About 2,260 random operations compared: the only differences are the ones listed in DESIGN.md.

**3. The schedule kept on the phone.** `worker.js` answers what the server used to and saves before it answers; `page.js` adds the
first-time choice and copies; `build.mjs` puts it all in `phone/dist`.
- One solver setting changed (`cutLevel: 0`): the slowest ordinary re-plan went from 8 s to 1.1 s on the Mac, with the same costs. Extremely
  crowded weeks went from 33 s to 6 s at worst; 3 of 8 cost more than Python's plan, by up to 18%.
- Not tried yet on the iPhone itself: the code of steps 2 and 3, the share sheet, the file picker.

## 4. Comfortable on a phone

What's wrong at 390 points wide: the top bar runs off the screen, so Undo, + and ⋯ can't be reached; seven columns are too narrow to
read; text and buttons are small; the first-time choice has a red message behind it.

1. One day at a time on a narrow screen, still 6am to 6am, with a way to the days around it. The week on a wide one.
2. A top bar that fits, with everything reachable; messages on a line of their own.
3. The box, the card and the questions as panels at the bottom, where a thumb is. Buttons at least 44 points tall; typed text at
   least 16, or iOS zooms in.
4. Touch: hold to drag an event, its edges or empty space; scrolling never moves anything.
5. The Desiderata page and the priority line at the same width.
6. **Show screenshots, and adjust, before polishing** (`static/handheld.js`, `handheld.css`).
   Tried on the iPhone on 2026-12-26: adding, extending, and saving and opening copies work. Changed after that: the current event can be
   dragged, the card stays above the keyboard, sideways has one row above the week, **Move to…** another day, "tap" and "hold" in the text.
   Dragging no longer pins: it says where an event is wanted that day. Any one day can be pinned, or unpinned if it never moves.
7. Try it on the iPhone over home Wi-Fi, at an `https` address, with the invented week. Ask first. Try the share sheet, the file picker,
   holding and dragging in Safari itself, and what the keyboard covers when you name an event.

Tests first, at phone size with touch, in Chrome and WebKit. The Mac's layout and its tests stay as they are.

## 5. On the Home Screen, without a signal (now)

1. Built: the event names are out of the page's code, comments included, and a test looks for them in what's built. Colors come from the names, in the
   page only (`giveColors` in `static/index.html`).
2. Built: the phone keeps every file of the app, all of one version (`offline.js`). Not tried on the iPhone: the test address has a certificate it doesn't trust.
3. Built: the name Schedule and an icon (`manifest.json`, `icon/`).
4. Published 2026-12-26 at https://jeffrey-ke.github.io/schedule/. In WebKit it opens and plans there without a signal. The source is in the same
   repository, `jeffrey-ke/schedule`, and GitHub publishes each change merged into `main` once its tests pass. Fixes can be made from Claude's phone app (CLAUDE.md).
5. Next, on the phone: save a copy where the schedule is now, add the new address to the Home Screen, and open the copy *there*. Its storage is
   separate from Safari's. Try it in flight mode, and Save and Open a copy, turned sideways, and the way back from Desiderata.

## 6. A week of real use

1. Use it for a week, and save copies now and then.
2. If alerts or a widget are missed, wrap the same page as an iPhone app, reinstalled weekly. Check the solver's speed inside it first.
3. If not, stop here.

Tried before that, as it needs no app: **Send to Calendar** (2026-12-27), so that Apple's own Calendar widget shows the schedule, in StandBy too. What an
app would add: it could follow each change by itself, and have a widget of its own.
