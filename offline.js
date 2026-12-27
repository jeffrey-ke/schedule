const VERSION = "ZUaDzKOhK6kEJmCNwvbbLriGi+LGfbbgGLLW8LbteCQ=", FILES = {
 "common.js": "sha256-8JfNDwt7QSRKA4QMr1a0MooheHKysRUiRvBlUJ2Opps=",
 "common.css": "sha256-H04gqI8I4p2buX0j1YRYJZTnUujYsVDABJgEO48+o98=",
 "card.js": "sha256-QUs0V7XPE6FgvCm6XhZm5NBH9cdjv/qc5rENfQokB2k=",
 "card.css": "sha256-zVv+vDDvUB44b6EpN7PAfS1HFLh0MXNlUrwi1v2EoM8=",
 "handheld.js": "sha256-aljgE0IqwFtZLARbhVHvfvQYgtxLK329UJfuimitlCM=",
 "handheld.css": "sha256-cwOK5LFzg0Ze60f5TvdHLuwAFBbAriIX7NEL0TCmOEI=",
 "page.js": "sha256-BYmZdl6yYBpZhktfIR6hglHuSH86XxiWDVGmI7t/K2U=",
 "example.toml": "sha256-QIlZz0ByM862c6YuSaPOCNdUhYuoEqB/6tAagOzypX8=",
 "manifest.json": "sha256-KS+bnY7aURMCmex4IIljidejaLC2kh0LQ2eZlhtLWYQ=",
 "icon-180.png": "sha256-mGjzfu/gB8S/MaWiFb0EGhOGafMKsO/an7k03De9zM8=",
 "icon-192.png": "sha256-mmDH1oIRYwHMWc2agj0s90hnS2scb7tgiK7I9TbchdA=",
 "icon-512.png": "sha256-xrR3OkssstKmo9XoiY13R6KI6Sjdw3svn9MxprD6Knk=",
 "fullcalendar.js": "sha256-ZztCtsADLKbUFK/X6nOYnJr0eelmV2X3dhLDB/JK6fM=",
 "cpsat.wasm": "sha256-aIJlp1Rip13ywTca+GhwQ1rFucgVzZSuGi/YK9V7yhs=",
 "index.html": "sha256-CVk0mZLqQjkYhpkx6wAGp+lx4iM0tvRqWcxIQn3qwIs=",
 "desiderata.html": "sha256-7dgLuTOtSBlZ1fdFXkzzZAdA3RcVccGtzFIIM6GyPYg=",
 "worker.js": "sha256-FzHem42frE7r2WQ3hGL568jFKYs6J6c+GiIQQDc9pQ8="
};

// The service worker: it keeps every file of the app on the phone, so it opens without a signal. build.mjs puts two things ahead of
// this: VERSION, and FILES, which has the name of each file and a checksum of what's in it.
const CACHE = `schedule ${VERSION}`;  // other pages can share this address, and its caches

// All of them as they should be, or none: while a new version is being published, some can still be old. Then the browser tries again
// later. Once it has them they wait until the app is closed, so an open one never gets files of two versions.
oninstall = e => e.waitUntil(caches.open(CACHE).then(cache =>
  cache.addAll(Object.entries(FILES).map(([name, integrity]) => new Request(name, { integrity, cache: "no-cache" })))));

onactivate = e => e.waitUntil(caches.keys().then(names =>
  Promise.all(names.filter(name => name.startsWith("schedule ") && name !== CACHE).map(name => caches.delete(name)))));

onfetch = e => {
  const url = e.request.url.split(/[?#]/)[0], page = url === registration.scope ? "index.html" : url;
  e.respondWith(caches.open(CACHE).then(cache => cache.match(page)).then(kept => kept ?? fetch(e.request)));
};
