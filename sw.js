// Ringside offline cache. Bump V when files change so phones pick up the update.
const V = 'ringside-v11';
const FILES = ['./', 'index.html', 'guide.html', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(V).then(c => c.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== V).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// Serve from the phone first (works offline), refresh the copy in the background when online.
self.addEventListener('fetch', e => {
  const r = e.request;
  if (r.method !== 'GET' || new URL(r.url).origin !== location.origin) return;
  const net = fetch(r).then(res => {
    if (res.ok) caches.open(V).then(c => c.put(r, res.clone()));
    return res;
  });
  e.waitUntil(net.catch(() => {}));
  e.respondWith(
    caches.match(r, { ignoreSearch: true }).then(hit => hit || net.catch(() => caches.match('index.html')))
  );
});
