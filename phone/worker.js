// What the pages ask, answered here instead of by a server, off the page's own thread. The schedule and its history are one
// value in this browser's own storage, saved before each reply. One request at a time, in every tab.
import { get, set } from "idb-keyval";
import { START, operate } from "./app.js";
import { Mistake, clock } from "./plan.js";
import { loadSolver } from "./solver.js";

const STEPS = 100;  // how many can be undone: they're saved each time too

const solver = loadSolver({ locateFile: () => new URL("cpsat.wasm", location.href).href })
  .catch(e => () => { throw new Mistake(`The planner couldn't start (${e.message}). Close this and open it again.`); });

async function answer({ path, body, now }) {
  const before = await get("state") ?? START;
  const { state, ...reply } = operate(before, path, body, { now: clock(now), solver: await solver });
  if (Object.keys(state).some(k => state[k] !== before[k])) {
    try {
      await set("state", { ...state, undo: state.undo.slice(-STEPS) });
    } catch (e) {
      return { status: 507, body: { detail: `That couldn't be saved, so nothing was changed (${e.message}).` } };
    }
  }
  return reply;
}

onmessage = ({ data: { id, ...request } }) => navigator.locks.request("schedule", () => answer(request))
  .catch(e => ({ status: 500, body: { detail: `Something went wrong: ${e.message}` } }))
  .then(reply => postMessage({ id, ...reply }));
