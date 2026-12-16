// IoT Sulama - Cache Temizleme ve Kendi Kendini Sıfırlama Servisi
self.addEventListener('install', (e) => {
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(keys.map((key) => caches.delete(key)));
    }).then(() => self.registration.unregister())
  );
  self.clients.claim();
});

// Hiçbir isteği önbelleğe alma, her zaman doğrudan canlı sunucudan çek
self.addEventListener('fetch', (e) => {
  return;
});
