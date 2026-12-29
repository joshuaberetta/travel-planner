/* The service worker: an offline copy of what's next, and notifications.
   It never caches app pages or anyone's data beyond the one offline page. */
const CACHE = "offline-v1";
const OFFLINE = "/offline/";

async function refresh() {
  try {
    const response = await fetch(OFFLINE, { credentials: "same-origin", cache: "no-store" });
    const cache = await caches.open(CACHE);
    if (response.ok) await cache.put(OFFLINE, response);
    else await cache.delete(OFFLINE); // signed out: keep nothing
  } catch { /* no connection: keep what we have */ }
}

self.addEventListener("install", (event) => { self.skipWaiting(); event.waitUntil(refresh()); });
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("message", (event) => {
  if (event.data === "refresh") event.waitUntil(refresh());
  if (event.data === "forget") event.waitUntil(caches.delete(CACHE));
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.mode !== "navigate" || request.method !== "GET") return;
  const path = new URL(request.url).pathname;
  if (path.startsWith("/accounts/logout")) event.waitUntil(caches.delete(CACHE));
  event.respondWith(
    fetch(request).catch(async () => {
      const kept = await caches.match(OFFLINE);
      return kept || new Response("<h1>No connection</h1><p>Open this again when you're back online.</p>", { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } });
    }),
  );
});

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { /* not ours */ }
  // Something is always shown: an iPhone drops a site that takes a push and shows nothing.
  event.waitUntil(self.registration.showNotification(data.title || "{{ site|escapejs }}", {
    body: data.body || "", tag: data.tag || undefined, data: { url: data.url || "/" },
    icon: "{{ icon }}", badge: "{{ icon }}",
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin).href;
  event.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of open) if ("focus" in client) { await client.navigate(url).catch(() => {}); return client.focus(); }
    return self.clients.openWindow(url);
  })());
});
