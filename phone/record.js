// What happened lately, for when something goes wrong: the last requests, and what each one changed. It knows nothing about what they do.
//
//   step: { at, path, body, version, ms, status,       without a status, it never finished
//           did: what Undo calls it, said: why it was refused or went wrong,
//           changed: { entries: { id: [before, after] }, desiderata: [where, before, after], simulated: [before, after] } }
//
// Before or after is null if there was none. So the steps lead back, one by one, from the files as they are now.
import { parse } from "./text.js";

const entries = live => new Map((live ? parse(live).entry ?? [] : []).map(e => [e.id, e]));

function changes(before, after) {
  const changed = {}, a = entries(before.live), b = entries(after.live);
  const ids = [...new Set([...a.keys(), ...b.keys()])].filter(id => JSON.stringify(a.get(id)) !== JSON.stringify(b.get(id)));
  if (ids.length) changed.entries = Object.fromEntries(ids.map(id => [id, [a.get(id) ?? null, b.get(id) ?? null]]));
  if (before.desiderata !== after.desiderata) changed.desiderata = replaced(before.desiderata, after.desiderata);
  if (before.simulated !== after.simulated) changed.simulated = [before.simulated, after.simulated];
  return changed;
}

function replaced(a, b) {  // the one stretch of text that differs
  let from = 0, end = 0;
  while (from < Math.min(a.length, b.length) && a[from] === b[from]) from++;
  while (end < Math.min(a.length, b.length) - from && a.at(-1 - end) === b.at(-1 - end)) end++;
  return [from, a.slice(from, a.length - end), b.slice(from, b.length - end)];
}

// The step once it's answered, or null if it isn't worth keeping: nothing changed and nothing went wrong. A preview is refused at every other letter.
export function finished(step, before, { state, status, body }) {
  const changed = state === before ? {} : changes(before, state), wrong = status >= (step.path === "/api/preview" ? 500 : 400);
  if (!wrong && !Object.keys(changed).length) return null;
  return { ...step, status, did: state.undo.length > before.undo.length ? state.undo.at(-1).label : undefined, said: wrong ? body.detail : undefined, changed };
}

// What can still be undone, as steps: all that's known from before there was a record.
export const earlier = state => state.undo.map(({ label, before }, i) => {
  const after = state.undo[i + 1]?.before ?? state, [now, was] = before.desiderata ?? [];
  return { at: /solved at (.{16})/.exec(after.live)?.[1], did: label, status: 200,
           changed: changes({ ...before, desiderata: was }, { ...after, desiderata: now }) };
});
