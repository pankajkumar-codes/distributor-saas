// Kartaa's service worker (#805). It exists so phone browsers offer to install Kartaa as an app (Chrome's install
// banner needs a worker with a fetch handler), and to show a plain "You're offline" page when a page cannot load.
//
// What it stores: ONE static file, /offline.html. Never pages, scripts, API answers, invoices, GST data or anything
// about the signed-in business. It only handles page loads (navigations), always from the network first, so a new
// deploy shows at once; API calls, scripts and pictures go to the network as if there were no worker.
// Changing this file: bump CACHE so phones drop the old copy of offline.html.
const CACHE = "kartaa-offline-v1";
const OFFLINE = "/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.add(new Request(OFFLINE, { cache: "reload" })))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name)));
      if (self.registration.navigationPreload) await self.registration.navigationPreload.enable();
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return;
  event.respondWith(
    (async () => {
      try {
        const preloaded = await event.preloadResponse;
        return preloaded || (await fetch(event.request));
      } catch {
        return (await caches.match(OFFLINE)) || Response.error();
      }
    })(),
  );
});
