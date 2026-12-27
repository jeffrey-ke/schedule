// Lets the Python tests call the phone's code: one JSON request per line in, one reply per line out. See conftest.py.
import readline from "node:readline";
import { operate } from "../phone/app.js";
import { liveText, minutes, solve } from "../phone/plan.js";
import { earlier, finished } from "../phone/record.js";
import { asBytes, loadSolver } from "../phone/solver.js";

const solver = await loadSolver();
let problem = null;  // the last one solved
const watched = model => { problem = model; return solver(model); };

const calls = {
  minutes: ({ value }) => minutes(value),
  write: ({ entries, now }) => liveText(entries, now),
  solve({ desiderata, live, now, horizon }) {
    const lines = [];
    const entries = solve(desiderata, live, now, watched, { horizonDays: horizon, log: line => lines.push(line) });
    return { entries, lines, problem: Buffer.from(asBytes(problem)).toString("base64") };
  },
  finished: ({ step, before, after }) => finished(step, before, after),
  earlier: ({ state }) => earlier(state),
  operate: ({ state, path, body, now }) => operate(state, path, body, { now, solver }),
};

for await (const line of readline.createInterface({ input: process.stdin })) {
  const { call, ...args } = JSON.parse(line);
  let reply;
  try { reply = { result: calls[call](args) ?? null }; } catch (e) { reply = { error: e.message, stack: e.stack }; }
  process.stdout.write(JSON.stringify(reply) + "\n");
}
