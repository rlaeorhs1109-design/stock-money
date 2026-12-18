const CACHE_NAME = 'flowradar-pro-v2.11';
const DATA_CACHE_KEY = './data/market_data.json';
const ASSETS = ['./', './index.html', './manifest.json', './icon.svg'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(ASSETS)));
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  // 1) market_data.json: 항상 최신 네트워크 응답 우선(no-store), 성공 시 단일 키에 오프라인 백업 저장
  if (url.pathname.endsWith('/market_data.json') || req.url.includes('market_data.json')) {
    e.respondWith(
      fetch(req, { cache: 'no-store' })
        .then((res) => {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(DATA_CACHE_KEY, clone));
          }
          return res;
        })
        .catch(() => caches.match(DATA_CACHE_KEY).then((hit) => hit || caches.match(req)))
    );
    return;
  }

  // 2) HTML 문서(페이지 탐색 / index.html): Network-First로 UI 갱신 누락 방지
  if (req.mode === 'navigate' || url.pathname.endsWith('/') || url.pathname.endsWith('/index.html')) {
    e.respondWith(
      fetch(req, { cache: 'no-store' })
        .then((res) => {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put('./index.html', clone));
          }
          return res;
        })
        .catch(() => caches.match('./index.html').then((hit) => hit || caches.match(req)))
    );
    return;
  }

  // 3) 정적 아이콘/매니페스트 등 기타 자산: Cache-First
  e.respondWith(caches.match(req).then((cached) => cached || fetch(req)));
});
