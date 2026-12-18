/* ゆるり文庫 Service Worker
   - ページ（HTML）はネットワーク優先：古い本文を返さない。
     オフラインのときだけ、キャッシュ済みのトップページを開く。
   - 静的ファイル（アイコン・画像・manifest）はキャッシュ優先。
   キャッシュを更新したいときは CACHE のバージョンを上げる。 */
var CACHE = 'yururi-v7';
var PRECACHE = [
  '/',
  '/static/works/manifest.json',
  '/static/works/icons/icon-192.png',
  '/static/works/icons/icon-512.png',
  '/static/works/icons/apple-touch-icon.png',
  '/static/works/images/main-visual.webp',
  '/static/works/images/title-sky.webp'
];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return cache.addAll(PRECACHE);
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (key) {
        if (key !== CACHE) return caches.delete(key);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.indexOf('/static/') === 0) {
    /* 静的ファイル：キャッシュ優先、なければ取得して保存 */
    event.respondWith(
      caches.match(req).then(function (cached) {
        return cached || fetch(req).then(function (res) {
          var copy = res.clone();
          caches.open(CACHE).then(function (cache) { cache.put(req, copy); });
          return res;
        });
      })
    );
    return;
  }

  /* ページ：ネットワーク優先。オフラインならキャッシュ、それもなければトップ */
  event.respondWith(
    fetch(req).then(function (res) {
      if (url.pathname === '/') {
        var copy = res.clone();
        caches.open(CACHE).then(function (cache) { cache.put('/', copy); });
      }
      return res;
    }).catch(function () {
      return caches.match(req).then(function (cached) {
        return cached || caches.match('/');
      });
    })
  );
});
