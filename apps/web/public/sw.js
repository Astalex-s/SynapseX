const OFFLINE_CACHE = "synapsex-offline-v1";
const OFFLINE_PAGE = "/offline.html";

self.addEventListener("install", (event) => {
  // This public document is the only resource stored by the service worker.
  event.waitUntil(caches.open(OFFLINE_CACHE).then((cache) => cache.add(OFFLINE_PAGE)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key.startsWith("synapsex-offline-") && key !== OFFLINE_CACHE)
        .map((key) => caches.delete(key)),
    )).then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || request.mode !== "navigate" ||
      url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  // Auth failures and HTTP errors reach the browser unchanged. Only a network error uses the fallback.
  event.respondWith(fetch(request).catch(async () => (
    (await caches.match(OFFLINE_PAGE)) ?? Response.error()
  )));
});
