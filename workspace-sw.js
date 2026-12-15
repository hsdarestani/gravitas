const STATIC_CACHE = 'gravitas-workspace-static-v31';
const SHELL = [
  '/workspace/',
  '/workspace.html',
  '/assets/favicon.svg',
  '/assets/local-fonts.css',
  '/assets/gravitas.css',
  '/assets/ws/ws.css',
  '/assets/ws/ws-member-lms.js',
  '/assets/ws/ws-platform.js',
  '/assets/ws/ws-meetings.js',
  '/assets/ws/ws-core-assets.js',
  '/assets/ws/ws-math.js',
  '/assets/ws/ws-math.css',
  '/assets/gravitas-icons.js?v=20261121-src1',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then(async (cache) => {
      for (const url of SHELL) {
        try { await cache.add(url); } catch { /* one optional asset must not block install */ }
      }
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key.startsWith('gravitas-workspace-') && key !== STATIC_CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith('/api/')) {
    // Authenticated API responses are deliberately never cached. Course
    // snapshots that the learner explicitly saves for offline use live in
    // user-scoped browser storage instead.
    return;
  }

  if (request.mode === 'navigate' && url.pathname.startsWith('/workspace/')) {
    event.respondWith(fetch(request).catch(async () =>
      (await caches.match('/workspace/', {cacheName: STATIC_CACHE})) ||
      (await caches.match('/workspace.html', {cacheName: STATIC_CACHE})) ||
      Response.error()
    ));
    return;
  }

  if (url.pathname.startsWith('/assets/')) {
    const cached = caches.match(request, {cacheName: STATIC_CACHE}).catch(() => undefined);
    const network = fetch(request).then((response) => {
      // Tee the body before handing the response to the browser. Opening the
      // cache can finish after the browser has started consuming the body.
      if (response.ok && response.status !== 206) {
        const copy = response.clone();
        const write = caches.open(STATIC_CACHE).then((cache) => cache.put(request, copy));
        return {response, write};
      }
      return {response};
    });
    event.waitUntil(network.then(({write}) => write).catch(() => {}));
    event.respondWith(cached.then((hit) => hit || network.then(({response}) => response)));
  }
});
