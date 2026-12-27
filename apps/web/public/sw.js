/* MindMeet AI Service Worker — MIMARI.md kuralı:
 * YALNIZ sürümlü statik kaynakları (/assets/*, /icons/*, /manifest.webmanifest) önbelleğe alır.
 * Özel API (/api/*), ses kayıtları, transkriptler ve paylaşım bağlantıları ASLA ortak cache'e girmez!
 */
const CACHE_NAME = 'mindmeet-static-v1';

self.addEventListener('install', (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(['/manifest.webmanifest', '/icons/mindmeet-icon.svg']))
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET') return;
  if (url.origin !== self.location.origin) return;

  // Özel API, ses, metin, paylaşım ve sağlık yollarını ASLA önbellekleme!
  if (
    url.pathname.startsWith('/api/') ||
    url.pathname.startsWith('/ws/') ||
    url.pathname.startsWith('/shares/')
  ) {
    return;
  }

  // Yalnız sürümlü statik varlıkları cache-first sun
  if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/')) {
    event.respondWith(
      caches.match(event.request).then(
        (cached) =>
          cached ||
          fetch(event.request).then((resp) => {
            if (resp.ok) {
              const copy = resp.clone();
              caches.open(CACHE_NAME).then((c) => c.put(event.request, copy));
            }
            return resp;
          })
      )
    );
  }
});
