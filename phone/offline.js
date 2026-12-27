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
