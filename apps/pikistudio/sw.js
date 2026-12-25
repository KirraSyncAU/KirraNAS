// PikiStudio service worker — precaches the whole app shell (including the
// vendored Tailwind/Lucide/font assets) so the editor works fully offline
// after the first load. Bump CACHE_NAME on every release; old caches are
// deleted on activate.
const CACHE_NAME = 'pikistudio-v6';
const ASSETS = [
  './',
  './index.html',
  './manifest.json',
  './icon.svg',
  './assets/logo.svg',
  './assets/banner.svg',
  './vendor/tailwind-3.4.17.js',
  './vendor/lucide-0.460.0.min.js',
  './vendor/fonts.css',
];
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(ASSETS)).catch(() => {}));
  self.skipWaiting();
});
self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  // KirraNAS API calls (media browse/import/save) must always hit the
  // network with the KirraNAS session — never serve them from cache.
  if (new URL(e.request.url).pathname.includes('/api/')) return;
  // Only handle our own origin. Cross-origin requests (e.g. media imported
  // from a URL) must fail cleanly when offline, never receive index.html
  // in place of the real file.
  if (new URL(e.request.url).origin !== self.location.origin) return;
  e.respondWith(
    caches.match(e.request).then((res) => res || fetch(e.request).catch(() =>
      e.request.mode === 'navigate' ? caches.match('./index.html') : Response.error()))
  );
});
