const CACHE_NAME = 'curia-v2';
const STATIC_ASSETS = [
  '/',
  '/static/manifest.json',
  '/static/css/images/icon-192.png',
  '/static/css/images/icon-512.png',
  '/offline'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(STATIC_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
});

self.addEventListener('fetch', event => {
  event.respondWith(
    fetch(event.request).catch(() =>
      caches.match(event.request) || caches.match('/offline')
    )
  );
});