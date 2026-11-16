/* Service Worker：network-first（本地开发改代码能及时生效，离线时才回退缓存） */
const CACHE = 'analytics-platform-v1';
const ASSETS = [
  './',
  './index.html',
  './analytics-platform.html',
  './manifest.webmanifest',
  './vendor/echarts.min.js',
  './vendor/xlsx.full.min.js',
  './icon-192.png',
  './icon-512.png'
];

self.addEventListener('install', (e) => {
  e.waitUntil(
    caches.open(CACHE)
      .then((c) => c.addAll(ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  // 只接管同源请求；跨源（GitHub API 等）直接放行
  if (url.origin !== location.origin) return;

  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(e.request, copy));
        }
        return res;
      })
      .catch(() =>
        caches.match(e.request).then((m) => m || caches.match('./index.html').then((x) => x || caches.match('./analytics-platform.html')))
      )
  );
});
