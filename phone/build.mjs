// Puts the pages, the planner and the solver in one folder of plain files that needs no server: node phone/build.mjs [folder]
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { build } from "esbuild";

const here = import.meta.dirname, pages = path.join(here, "..", "static"), out = path.resolve(process.argv[2] ?? path.join(here, "dist"));
const files = [];  // everything the app is made of
const add = name => { files.push(name); return path.join(out, name); };
const from = (folder, name, as = name) => fs.copyFileSync(path.join(folder, name), add(as));

fs.mkdirSync(out, { recursive: true });
for (const name of ["common.js", "common.css", "card.js", "card.css", "handheld.js", "handheld.css"]) from(pages, name);
from(here, "page.js");
from(here, "calendar.js");
from(here, "Send-Schedule.shortcut");
from(here, "example.toml");
from(here, "manifest.json");
for (const size of [180, 192, 512]) from(path.join(here, "icon"), `icon-${size}.png`);
from(path.join(here, "node_modules/fullcalendar"), "index.global.min.js", "fullcalendar.js");
from(path.join(here, "node_modules/cpsat-js/build/portable"), "cpsat.wasm");

// The same pages, with everything beside them instead of at the server's addresses, page.js ahead of their own scripts, and a name and
// icon for the Home Screen.
const HOME = `<link rel="manifest" href="manifest.json">
<link rel="apple-touch-icon" href="icon-180.png">
<link rel="icon" href="icon-192.png">
<meta name="apple-mobile-web-app-title" content="Schedule">`;
for (const name of ["index.html", "desiderata.html"]) {
  let html = fs.readFileSync(path.join(pages, name), "utf8");
  const swap = (what, to) => {
    if (!html.includes(what)) throw new Error(`${name} no longer has ${what}`);
    html = html.replaceAll(what, to);
  };
  swap('<link rel="icon" href="data:,">', HOME);
  swap("https://cdn.jsdelivr.net/npm/fullcalendar@6.1.22/index.global.min.js", "fullcalendar.js");
  swap('<script src="/static/common.js">', '<script src="page.js"></script>\n<script src="/static/common.js">');
  swap("/static/", "");
  swap('href="/desiderata"', 'href="desiderata.html"');
  if (name === "desiderata.html") swap('href="/"', 'href="index.html"');
  fs.writeFileSync(add(name), html);
}

const VERSION = JSON.stringify(process.env.GITHUB_SHA?.slice(0, 7) ?? "not published");  // a report says which commit it's about
for (const name of ["worker.js", "report.js"]) {
  await build({ entryPoints: [path.join(here, name)], outfile: add(name), bundle: true, minify: true, format: "esm", define: { VERSION },
                target: "safari17", external: ["node:*"], logLevel: "warning" });
}

// What offline.js keeps on the phone. Any change to a file makes it a new version.
const sum = data => crypto.createHash("sha256").update(data).digest("base64");
const list = JSON.stringify(Object.fromEntries(files.map(name => [name, `sha256-${sum(fs.readFileSync(path.join(out, name)))}`])), null, 1);
fs.writeFileSync(path.join(out, "offline.js"), `const VERSION = "${sum(list)}", FILES = ${list};\n\n${fs.readFileSync(path.join(here, "offline.js"), "utf8")}`);
