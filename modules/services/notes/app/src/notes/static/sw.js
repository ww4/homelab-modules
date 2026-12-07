/* Service worker: read offline, and keep the app shell instant.
 *
 * ⚠️ THIS ORIGIN PREVIOUSLY RAN SILVERBULLET'S PWA. notes.example.com
 * served SilverBullet until 2026-11-09, so a phone that installed it still has
 * that service worker and its caches registered here. This worker therefore
 * claims control immediately and deletes every cache that is not ours —
 * otherwise the old worker keeps answering and serves a dead app's shell.
 */
// v2: drops the v1 data cache, which held stale copies of single notes.
// v3: re-caches the shell straight from the box (see below).
var VERSION = "notes-v3";
var SHELL = VERSION + "-shell";
var DATA = VERSION + "-data";
var SHELL_URLS = ["/", "/manifest.webmanifest", "/icon.svg"];

self.addEventListener("install", function (ev) {
  ev.waitUntil(
    caches.open(SHELL).then(function (c) {
      // cache: "reload" skips the browser's HTTP cache, which may still hold
      // the page served with Last-Modified 1970 and treat it as fresh for
      // years (2026-12-07). Without it this would cache the OLD page again.
      return c.addAll(SHELL_URLS.map(function (u) { return new Request(u, {cache: "reload"}); }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener("activate", function (ev) {
  ev.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (k) {
        if (k !== SHELL && k !== DATA) return caches.delete(k);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

function networkFirst(req, cacheName) {
  return fetch(req).then(function (res) {
    if (res && res.ok) {
      var copy = res.clone();
      caches.open(cacheName).then(function (c) { c.put(req, copy); });
    }
    return res;
  }).catch(function (err) {
    return caches.match(req).then(function (hit) {
      if (hit) return hit;
      throw err;
    });
  });
}

self.addEventListener("fetch", function (ev) {
  var req = ev.request;
  if (req.method !== "GET") return;                 // writes are the outbox's job
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // The listing: fresh when we can, last-known when we can't.
  //
  // NOT single notes (/api/note), since 2026-12-07. This cached the body as
  // it was when the note was last OPENED, and saves never refreshed it, so an
  // offline open showed the note minus everything saved since. The page keeps
  // its own copy of each body, updated on every save, and falls back to that
  // when the box can't be reached; a stale answer from here would stop it
  // from ever looking.
  if (url.pathname === "/api/notes") {
    ev.respondWith(networkFirst(req, DATA));
    return;
  }
  // Never cache the health probe — a cached 200 would claim the box is up.
  if (url.pathname === "/healthz") return;

  // The shell: the box's current page when it answers within a few seconds,
  // else the cached one. It was cache-first, which meant every load ran the
  // PREVIOUS version and a reload after a deploy got the old code again —
  // the page's own reload-on-new-build (2026-12-07) needs the new page.
  if (url.pathname === "/" || SHELL_URLS.indexOf(url.pathname) >= 0) {
    ev.respondWith(
      caches.match(req).then(function (hit) {
        // no-store: ask the BOX, never the browser's HTTP cache (see install).
        var net = fetch(req.url, {cache: "no-store", credentials: "same-origin"}).then(function (res) {
          if (res && res.ok) {
            var copy = res.clone();
            caches.open(SHELL).then(function (c) { c.put(req, copy); });
          }
          return res;
        });
        if (!hit) return net;
        // A dropped tunnel can hang rather than fail; don't wait on it.
        var slow = new Promise(function (resolve) { setTimeout(function () { resolve(hit); }, 3000); });
        return Promise.race([net.catch(function () { return hit; }), slow]);
      })
    );
  }
});
