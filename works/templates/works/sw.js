/* ゆるり文庫 Service Worker
   - タブ先ページ（探す/感想/朗読/電話/マイページ）は、先読みで
     キャッシュに入れておき、遷移時はネットワークと競争させる。
     サーバー応答が速ければ最新ページ、遅ければキャッシュを即表示し、
     裏でキャッシュを最新に更新する（次回は新しい内容になる）。
     ※ iPhone の Safari は <link rel="prefetch"> 非対応のため、
       先読みはページ側の fetch 経由でここに届く。
   - それ以外のページ（作品本文など）はネットワーク優先：
     古い本文を返さない。オフラインのときだけキャッシュ/トップ。
   - 静的ファイル（アイコン・画像・manifest）と Bootstrap のCSSは
     キャッシュ優先。
   キャッシュを更新したいときは CACHE のバージョンを上げる。 */
var CACHE = 'yururi-v29';
/* 大きい画像（main-visual 約440KB・title-sky 約701KB）はプリキャッシュしない。
   バージョン更新のたびに約1.1MBを取り直すと、本文の読み込みと競合するため。
   どちらも表示されたときに下の静的ファイル処理で保存される（runtime cache）ので、
   2回目以降は今まで通りキャッシュから出る。初回表示だけネットワークから取る。 */
var PRECACHE = [
  '/',
  '/static/works/manifest.json',
  '/static/works/icons/icon-192.png',
  '/static/works/icons/icon-512.png',
  '/static/works/icons/apple-touch-icon.png'
];
/* 下部タブの行き先。ここだけ「遅ければキャッシュ即表示」にする */
var TAB_PAGES = ['/', '/impressions/', '/readings/', '/rooms/', '/mypage/'];
/* サーバー応答をこの時間だけ待って、来なければキャッシュを出す */
var TAB_WAIT_MS = 300;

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
    }).then(function () {
      /* ページ遷移の読み込みをService Workerの起動と並行させる（体感速度） */
      if (self.registration.navigationPreload) {
        return self.registration.navigationPreload.enable();
      }
    }).then(function () { return self.clients.claim(); })
  );
});

function cachePut(request, response) {
  if (!response || !response.ok) return Promise.resolve();
  var copy = response.clone();
  return caches.open(CACHE).then(function (cache) {
    return cache.put(request, copy);
  }).catch(function () {});
}

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);

  /* Bootstrap のCSS（CDN）：毎回取り直さずキャッシュから出す。
     これが無いとタブ遷移のたびに描画がCDN応答待ちになることがある。 */
  if (url.hostname === 'cdn.jsdelivr.net' && url.pathname.slice(-4) === '.css') {
    event.respondWith(
      caches.match(req).then(function (cached) {
        if (cached) return cached;
        return fetch(req).then(function (res) {
          cachePut(req, res);
          return res;
        });
      })
    );
    return;
  }

  if (url.origin !== self.location.origin) return;

  if (url.pathname.indexOf('/static/') === 0) {
    /* 静的ファイル：キャッシュ優先、なければ取得して保存 */
    event.respondWith(
      caches.match(req).then(function (cached) {
        return cached || fetch(req).then(function (res) {
          cachePut(req, res);
          return res;
        });
      })
    );
    return;
  }

  var isTabPage = TAB_PAGES.indexOf(url.pathname) !== -1;
  var isPrefetch = req.headers.get('X-Yururi-Prefetch') === '1';

  /* 先読み（ページ側 fetch）：ネットワークから取ってキャッシュに入れるだけ */
  if (isPrefetch && isTabPage) {
    event.respondWith(
      fetch(req).then(function (res) {
        return cachePut(url.pathname, res).then(function () { return res; });
      }).catch(function () {
        return caches.match(url.pathname).then(function (cached) {
          return cached || new Response('', { status: 504 });
        });
      })
    );
    return;
  }

  if (isTabPage && req.mode === 'navigate') {
    /* タブ遷移：ネットワークとキャッシュを競争させる。
       応答が速ければ最新ページ、TAB_WAIT_MS を過ぎたらキャッシュを即表示。
       どちらでも裏のネットワーク結果でキャッシュを最新にしておく。 */
    var network = Promise.resolve(event.preloadResponse).then(function (preloaded) {
      return preloaded || fetch(req);
    }).then(function (res) {
      return cachePut(url.pathname, res).then(function () { return res; });
    });
    /* キャッシュ表示後も更新を最後までやらせる */
    event.waitUntil(network.catch(function () {}));
    event.respondWith(
      caches.match(url.pathname).then(function (cached) {
        if (!cached) {
          return network.catch(function () { return caches.match('/'); });
        }
        return Promise.race([
          network,
          new Promise(function (resolve) {
            setTimeout(function () { resolve(cached); }, TAB_WAIT_MS);
          })
        ]).catch(function () { return cached; });
      })
    );
    return;
  }

  /* その他のページ：ネットワーク優先。オフラインならキャッシュ、それもなければトップ。
     先読み（プリフェッチ）や並行読み込みの結果があればそれを使い、速くする。 */
  event.respondWith(
    Promise.resolve(event.preloadResponse).then(function (preloaded) {
      return preloaded || fetch(req);
    }).then(function (res) {
      if (url.pathname === '/' && res.ok) {
        return cachePut('/', res).then(function () { return res; });
      }
      return res;
    }).catch(function () {
      return caches.match(req).then(function (cached) {
        return cached || caches.match('/');
      });
    })
  );
});
