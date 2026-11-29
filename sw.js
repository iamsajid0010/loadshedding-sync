/* LoadShedding Sync service worker (hand-written, no dependencies).
 *  - App shell + static files: stale-while-revalidate, so the app opens offline after the first visit.
 *  - API GET requests: network first, falling back to the last cached response ("offline cache of last data").
 *  - Never touches non-GET requests (reports, logins) so nothing is silently replayed.
 */
const VERSION = "lss-v1";
const SHELL = "lss-shell-" + VERSION;
const DATA = "lss-data-" + VERSION;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL)
      .then((c) => c.addAll(["./", "./index.html", "./manifest.webmanifest", "./icons/icon-192.png", "./icons/icon.svg"]))
      .then(() => self.skipWaiting())
      .catch(() => self.skipWaiting()) // a missing optional file must not block installation
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => ![SHELL, DATA].includes(k)).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  if (url.pathname.includes("/api/")) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(DATA).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req).then((hit) => hit || new Response(JSON.stringify({ detail: "offline" }), {
          status: 503, headers: { "Content-Type": "application/json" } })))
    );
    return;
  }

  if (url.origin !== self.location.origin) return; // never cache third-party requests

  event.respondWith(
    caches.match(req).then((hit) => {
      const network = fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(SHELL).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => hit || (req.mode === "navigate" ? caches.match("./index.html") : Response.error()));
      return hit || network;
    })
  );
});
