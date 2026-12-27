// A phone: on a narrow screen one day at a time, with the days above it (handheld.css has the layout), and fingers on any screen.
// The page provides: calendar, maybe toDay(date) (whether it took the tap on that day), anchor() (the selected event's element), and calls drawDays when the dates change and showEdges when it's drawn.

const narrow = matchMedia("(max-width: 600px)");
const view = () => narrow.matches ? "timeGridDay" : "timeGridWeek";
narrow.addEventListener("change", () => calendar?.changeView(view()));

// ---- The days above the calendar: a tap goes to one, a swipe goes on to the next day (or, on the days themselves, week).

$("cal").insertAdjacentHTML("beforebegin", `<div id="days" role="group" aria-label="Week"></div>`);

function drawDays(now) {  // now: goes back to the current event. Without it, as on the Desiderata page, they're any week's days, without dates
  const shown = fmt(calendar.view.currentStart), monday = addMin(shown, -1440 * ((toDate(shown).getDay() + 6) % 7));
  const button = (label, onclick, date) => {
    const b = Object.assign(document.createElement("button"), { textContent: label, onclick });
    if (date && now) b.append(Object.assign(document.createElement("b"), { textContent: +date.slice(8, 10) }));
    if (date) b.dataset.date = date.slice(0, 10);
    if (date === shown) b.ariaCurrent = "date";
    return b;
  };
  $("days").replaceChildren(...DAYS.map((name, i) => {
    const date = fmt(new Date(toDate(monday).setDate(toDate(monday).getDate() + i)));
    return button(name, () => window.toDay?.(date) || calendar.gotoDate(toDate(date)), date);
  }), ...(now ? [button("Now", now)] : []));
}

function turn(days) {
  calendar.incrementDate({ days });
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  $("cal").animate([{ transform: `translateX(${Math.sign(days) * 40}px)`, opacity: .3 }, { transform: "none", opacity: 1 }], { duration: 180, easing: "ease-out" });
}

const HOLD = 400;  // ms a finger stays still before it drags. One that moves sooner is scrolling or swiping
const STILL = 8;   // px it may tremble meanwhile

for (const [id, days] of [["cal", 1], ["days", 7]]) {
  let from = null;
  const moved = ({ changedTouches: [t] }) => [t.clientX - from.x, t.clientY - from.y];
  $(id).addEventListener("touchstart", ev => {
    const [t] = ev.touches;
    from = narrow.matches && ev.touches.length === 1 ? { x: t.clientX, y: t.clientY, at: ev.timeStamp } : null;
  }, { passive: true });
  $(id).addEventListener("touchmove", ev => {
    if (!from || from.swiping || Math.hypot(...moved(ev)) <= STILL) return;
    if (ev.timeStamp - from.at < HOLD && !ev.target.closest(".fc-event-resizer, .grip")) from.swiping = true;
    else from = null;  // it's dragging something
  }, { passive: true });
  $(id).addEventListener("touchend", ev => {
    if (!from?.swiping) return;
    const [x, y] = moved(ev);
    if (Math.abs(x) > 50 && Math.abs(x) > 2 * Math.abs(y)) turn(x < 0 ? days : -days);
  });
}

// ---- Fingers on FullCalendar. It has no options for these three, so they reach inside (check them when upgrading it).

dragging.componentInteractions = dragging.componentInteractions.map(Interaction => class extends Interaction {
  constructor(settings) {
    super(settings);
    const drag = this.dragging, start = drag.startDelay;
    drag.emitter.on("pointermove", ev => {  // it only gives up a hold when something scrolls, which nothing does at the end of the day
      if (ev.isTouch && drag.delayTimeoutId && Math.hypot(ev.deltaX, ev.deltaY) > STILL) drag.pointer.wasTouchScroll = true;
    });
    if (Interaction.moves) drag.startDelay = ev => {  // it drags a selected event at once, though you may be scrolling
      if (ev.isTouch) drag.delay = HOLD;
      start.call(drag, ev);
    };
  }
});

let finger = false;  // whether the last touch was one, not a mouse
addEventListener("pointerdown", ev => { finger = ev.pointerType === "touch"; }, true);

function showEdges() {  // it lets a finger drag the edges of only the event it calls selected
  const el = finger && selected && anchor(), id = el?.fcSeg?.eventRange.instance.instanceId;
  if (id) calendar.dispatch({ type: "SELECT_EVENT", eventInstanceId: id });
}

// ---- The keyboard lies over the page without changing its size, so the card moves up by as much.

function keyboard() {
  const { height, offsetTop, scale } = visualViewport;
  document.documentElement.style.setProperty("--above", `${scale === 1 ? offsetTop : 0}px`);  // iPhones also push the page up
  document.documentElement.style.setProperty("--keys", `${scale === 1 ? Math.max(0, innerHeight - height - offsetTop) : 0}px`);  // or it's zoomed in
}
for (const kind of ["resize", "scroll"]) visualViewport.addEventListener(kind, keyboard);

// ---- The panels at the bottom: scroll so the selected event is above the one that's open.

function uncover() {
  const panel = ["card", "ops"].map($).find(e => e && !e.hidden), el = panel && anchor(), scroller = el?.closest(".fc-scroller");
  if (!narrow.matches || !scroller) return;
  const view = scroller.getBoundingClientRect(), top = panel.getBoundingClientRect().top, at = el.getBoundingClientRect();
  $("cal").style.setProperty("--covered", `${Math.max(0, view.bottom - top)}px`);  // room to scroll the end of the day up
  const hidden = Math.min(at.bottom - top + 14, at.top - view.top - 14);
  if (hidden > 0) scroller.scrollTop += hidden;
}
