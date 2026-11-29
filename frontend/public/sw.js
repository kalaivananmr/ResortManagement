// Customer app service worker (installable web app for Android and iOS). Pages and assets are fetched from the
// network first and kept as a fallback for a weak connection. API calls (prices, availability, payments) are
// NEVER cached: they always come live from the server.
const CACHE = 'lakshmi-app-v1'
const SHELL = ['/book', '/my', '/manifest.webmanifest', '/icon-192.png', '/icon-512.png']

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()))
})
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()))
})
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api')) return
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        if (r.ok) { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)) }
        return r
      })
      .catch(() => caches.match(e.request).then((m) => m || caches.match(url.pathname.startsWith('/my') ? '/my' : '/book'))),
  )
})
