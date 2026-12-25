'use strict';
/* KirraPlay Suite service worker: cache the app shell only.
   Never cache /api (live library, rooms, signed stream URLs) or /auth. */
var CACHE = 'kirraplay-suite-shell-v9';
var SHELL = [
  './',
  './index.html',
  './app.js',
  './style.css',
  './manifest.webmanifest',
  './icon-play-192.png',
  './icon-media-192.png',
  './icon-cast-192.png',
  './icon-suite-192.png'
];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) { return cache.addAll(SHELL); })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (key) {
        return key === CACHE ? null : caches.delete(key);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (event) {
  var url = new URL(event.request.url);
  // API, auth and signed streams: always network, never cache.
  if (url.pathname.indexOf('/api/') !== -1 || url.pathname.indexOf('/auth/') !== -1) return;
  if (event.request.method !== 'GET') return;
  // Only handle same-origin shell files.
  if (url.origin !== self.location.origin) return;
  event.respondWith(
    caches.match(event.request, { ignoreSearch: true }).then(function (cached) {
      var network = fetch(event.request).then(function (response) {
        if (response && response.ok) {
          var copy = response.clone();
          caches.open(CACHE).then(function (cache) { cache.put(event.request, copy); });
        }
        return response;
      }).catch(function () { return cached; });
      // Network first for code/markup so updates land immediately
      // (stale shell caused 'stuck loading' after an update, Rasel
      // 26 Dec 2026); cache is the offline fallback.
      if (/\.(html|js|css)$/.test(url.pathname) || url.pathname.endsWith('/')) {
        return network.then(function (r) { return r || cached; })
                      .catch(function () { return cached; });
      }
      return cached || network;
    })
  );
});
