// "Send to Calendar": hands what's planned to a Shortcut (shortcut.py), which puts it in the iPhone's Calendar. A web page can't do that itself,
// or have a widget; the Calendar app has one. Loaded only when it's asked for.

const line = (...parts) => parts.join("@");  // no name has an @

// What the Shortcut is given: the days to replace, then each event in them.
function text({ now, entries }) {
  const from = `${now.slice(0, 10)} 00:00`, to = `${+from.slice(0, 4) + 1}${from.slice(4).replace("02-29", "02-28")}`;
  const events = entries.filter(e => e.start && e.happened && e.start >= from && e.start < to);
  return [line(from, to), ...events.map(e => line(e.start, e.end, e.name)).sort()].join("\n");
}

const HTML = `<dialog id="calendar">
  <h2 tabindex="-1" autofocus style="outline: 0">Send to Calendar</h2>
  <p>Puts what's planned from today on in your iPhone's Calendar, where its widget and StandBy can show it. It replaces what was sent before,
    and leaves your other events alone. Send again after changes: it doesn't follow by itself.</p>
  <details><summary>Set it up (once)</summary><ol>
    <li>In the Calendar app, add a calendar for this, such as Schedule.</li>
    <li><button>Get the Shortcut</button><br>Choose Shortcuts if it's there. If not, Save to Files, then tap it in the Files app.
      Add it, and choose that calendar when it asks.</li>
    <li>In Settings, Apps, Shortcuts, Advanced, turn on Allow Deleting Large Amounts of Data: it replaces two weeks of events at a time.</li>
    <li>Come back here and tap Send. Allow what it asks for.</li></ol></details>
  <p role="alert"></p>
  <a class="button" style="display: inline-block; margin-top: 12px; padding: 11px 18px; border-radius: 6px; background: var(--ink); color: #fff; font-weight: 600; text-decoration: none">Send</a> <button>Close</button></dialog>`;

async function shortcut() {  // by the share sheet: in an app on the Home Screen, a link to it shows the file as text
  const file = await (await fetch("Send-Schedule.shortcut")).blob();
  await phone.give([new File([file], "Send-Schedule.shortcut", { type: "application/octet-stream" })]);
}

export function send(state) {
  document.body.insertAdjacentHTML("beforeend", HTML);
  const dialog = document.getElementById("calendar"), go = dialog.querySelector(".button"), [get, close] = dialog.querySelectorAll("button");
  const say = text => { dialog.querySelector("[role=alert]").textContent = text; };
  dialog.querySelector("details").open = !localStorage.sent;
  go.href = `shortcuts://run-shortcut?name=Send-Schedule&input=text&text=${encodeURIComponent(text(state))}`;  // a real link: iOS follows one you tap
  go.onclick = () => { localStorage.sent = "yes"; dialog.close(); };
  get.onclick = () => { say(""); shortcut().catch(e => say(`That didn't work: ${e.message}`)); };
  close.onclick = () => dialog.close();
  dialog.onclose = () => dialog.remove();
  dialog.showModal();
}
