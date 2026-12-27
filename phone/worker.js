// What the pages ask, answered here instead of by a server, off the page's own thread. The schedule and its history are one
// value in this browser's own storage, saved before each reply. So is the record of what happened lately (record.js), which never
// gets in the way of that. One request at a time, in every tab.
import { get, set } from "idb-keyval";
import { START, operate } from "./app.js";
import { Mistake, clock } from "./plan.js";
import { earlier, finished } from "./record.js";
import { loadSolver } from "./solver.js";

const STEPS = 100;  // how many can be undone, and how many are in the record: they're saved each time too

const solver = loadSolver({ locateFile: () => new URL("cpsat.wasm", location.href).href })
  .catch(e => () => { throw new Mistake(`The planner couldn't start (${e.message}). Close this and open it again.`); });

async function answer({ path, body, now }) {
  const before = await get("state") ?? START, log = await get("log") ?? earlier(before);
  const step = { at: now, path, body, version: VERSION }, began = performance.now();
  const record = last => set("log", [...log, ...last ? [last] : []].slice(-STEPS)).catch(() => {});
  await record(step);  // if it never finishes, that shows
  const reply = await change(before, path, body, now);
  await record(finished({ ...step, ms: Math.round(performance.now() - began) }, before, reply));
  return { status: reply.status, body: reply.body };
}

async function change(before, path, body, now) {
  const failed = (status, detail) => ({ state: before, status, body: { detail } });
  let reply;
  try { reply = operate(before, path, body, { now: clock(now), solver: await solver }); } catch (e) {
    return failed(500, `Something went wrong: ${e.message}`);
  }
  const { state } = reply;
  if (Object.keys(state).every(k => state[k] === before[k])) return { ...reply, state: before };
  try {
    await set("state", { ...state, undo: state.undo.slice(-STEPS) });
  } catch (e) {
    return failed(507, `That couldn't be saved, so nothing was changed (${e.message}).`);
  }
  return reply;
}

onmessage = ({ data: { id, ...request } }) => navigator.locks.request("schedule", () => answer(request))
  .catch(e => ({ status: 500, body: { detail: `Something went wrong: ${e.message}` } }))
  .then(reply => postMessage({ id, ...reply }));
