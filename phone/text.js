// Edits to desiderata.toml that change only the lines they're about: comments and spacing stay. The parser says where everything is.
import { getStaticTOMLValue, parseTOML } from "toml-eslint-parser";
import { Mistake, toml } from "./plan.js";

export function parse(text) {
  try {
    return getStaticTOMLValue(parseTOML(text));
  } catch (e) {
    if (e.lineNumber === undefined) throw e;
    throw new Mistake(`${e.message} (line ${e.lineNumber})`);
  }
}

const line = (key, value) => `${key} = ${toml(value)}\n`;

export const add = (text, fields) =>
  text.replace(/\n+$/, "") + "\n\n[[event]]\n" + Object.entries(fields).map(([k, v]) => line(k, v)).join("");

// The [[event]] tables, in order: { key: where it is }
function tables(text) {
  const found = parseTOML(text).body[0].body.filter(n => n.type === "TOMLTable" && n.kind === "array" && n.resolvedKey[0] === "event");
  if (!found.length) throw new Mistake("The app can only change events written as [[event]], each field on its own line.");
  return found.map(table => new Map(table.body.map(pair => [pair.key.keys[0].name ?? pair.key.keys[0].value, pair])));
}

const lineStart = (text, at) => text.lastIndexOf("\n", at - 1) + 1;
const lineEnd = (text, at) => { const end = text.indexOf("\n", at); return end < 0 ? text.length : end + 1; };

// Event number i with some fields set, and those that are undefined taken out. New ones go below its last line.
export function change(text, i, fields) {
  const table = tables(text)[i], edits = [], added = [];  // edits: [from, to, what goes there]
  for (const [key, value] of Object.entries(fields)) {
    const pair = table.get(key);
    if (!pair) {
      if (value !== undefined) added.push([key, value]);
    } else if (value === undefined) {
      edits.push([lineStart(text, pair.range[0]), lineEnd(text, pair.range[1]), ""]);
    } else if (Array.isArray(value) && pair.value.type === "TOMLArray" && pair.value.elements.length === value.length) {
      const old = getStaticTOMLValue(pair.value);  // one by one: comments beside the others stay
      pair.value.elements.forEach((e, n) => { if (old[n] !== value[n]) edits.push([...e.range, toml(value[n])]); });
    } else {
      edits.push([...pair.value.range, toml(value)]);
    }
  }
  if (added.length) {
    const last = [...table.values()].at(-1), start = lineStart(text, last.range[0]), end = lineEnd(text, last.range[1]);
    const indent = text.slice(start, last.range[0]), newline = text[end - 1] === "\n" ? "" : "\n";
    edits.push([end, end, newline + added.map(([k, v]) => indent + line(k, v)).join("")]);
  }
  for (const [from, to, what] of edits.sort((a, b) => b[0] - a[0])) text = text.slice(0, from) + what + text.slice(to);
  return text;
}

// The text without event number i. Comments after an event's last line belong to what follows.
export function without(text, i) {
  tables(text);
  const lines = text.match(/[^\n]*\n|[^\n]+$/g);
  const heads = [...lines.keys()].filter(n => /^\s*\[\[\s*event\s*\]\]/.test(lines[n])).concat(lines.length);
  const start = heads[i];
  let end = heads[i + 1];
  while (!lines[end - 1].trim() || lines[end - 1].trimStart().startsWith("#")) end--;
  while (end < lines.length && !lines[end].trim()) end++;
  return [...lines.slice(0, start), ...lines.slice(end)].join("");
}
