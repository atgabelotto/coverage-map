// Offline support for the coverage map: keeps the app, its data and any map
// pieces already fetched, so saved countries keep working without a connection.
const SHELL = 'shell-v1', TILES = 'tiles-v1', BASE = 'base-v1';

self.addEventListener('install', e => {
  self.skipWaiting();
  e.waitUntil(caches.open(SHELL).then(c => c.addAll(['./', 'data/meta.json'])).catch(() => {}));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('shell-') && k !== SHELL).map(k => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET') return;
  if (url.pathname.endsWith('.pmtiles')) return e.respondWith(rangeCached(req));
  if (url.origin === location.origin) return e.respondWith(networkFirst(req, SHELL));
  if (/(^|\.)unpkg\.com$|fonts\.googleapis\.com$|fonts\.gstatic\.com$/.test(url.hostname)) return e.respondWith(cacheFirst(req, SHELL));
  if (url.hostname === 'tiles.openfreemap.org') return e.respondWith(networkFirst(req, BASE));
});

async function networkFirst(req, name) {
  try {
    const res = await fetch(req);
    // The page is kept under one key whatever the address, so the newest copy is the one used offline.
    if (res.ok) (await caches.open(name)).put(req.mode === 'navigate' ? new URL('./', location).href : req, res.clone()).catch(() => {});
    return res;
  } catch (err) {
    const hit = req.mode === 'navigate'
      ? await caches.match(new URL('./', location).href)
      : await caches.match(req, {ignoreSearch: req.url.includes('meta.json')});
    if (hit) return hit;
    throw err;
  }
}
async function cacheFirst(req, name) {
  const hit = await caches.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  // Scripts and fonts from other sites come back "opaque" (status hidden); keep them too.
  if (res.ok || res.type === 'opaque') (await caches.open(name)).put(req, res.clone()).catch(() => {});
  return res;
}
// The map file is read in byte ranges. Each range is stored under its own key
// (the Cache API can't hold 206 responses, so they're stored as 200 and replayed as 206).
async function rangeCached(req) {
  const range = req.headers.get('range');
  if (!range) return fetch(req);
  const key = req.url.split('#')[0] + (req.url.includes('?') ? '&' : '?') + 'range=' + range.replace(/[^0-9-]/g, '');
  const cache = await caches.open(TILES);
  const hit = await cache.match(key);
  if (hit) return new Response(await hit.arrayBuffer(), {status: 206, statusText: 'Partial Content', headers: hit.headers});
  const res = await fetch(req);
  if (res.status !== 206) return res;
  const body = await res.arrayBuffer();
  cache.put(key, new Response(body, {status: 200, headers: res.headers})).catch(() => {});
  return new Response(body, {status: 206, statusText: 'Partial Content', headers: res.headers});
}
