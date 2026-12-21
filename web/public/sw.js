/*
 * SalStar(살별) 서비스 워커
 *
 * - 화면(HTML)은 늘 네트워크에서 새로 받습니다. 연결이 없을 때만 저장해 둔 /offline을 보여 줍니다.
 * - Next.js 빌드 파일(/_next/static, 이름에 해시가 들어 있어 바뀌지 않음)과 아이콘은 한 번 받으면 저장해 둡니다.
 * - API(다른 주소)와 실시간 연결은 건드리지 않습니다. 별은 늘 지금 상태여야 하니까요.
 */

const VERSION = "v1";
const SHELL = `bamboo-shell-${VERSION}`;
const ASSETS = `bamboo-assets-${VERSION}`;
const PRECACHE = ["/offline", "/icon/192", "/icon/512"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith("bamboo-") && k !== SHELL && k !== ASSETS)
            .map((k) => caches.delete(k)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

function isAsset(url) {
  return url.pathname.startsWith("/_next/static/") || url.pathname.startsWith("/icon/");
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(async () => (await caches.match("/offline")) || Response.error()),
    );
    return;
  }

  if (isAsset(url)) {
    event.respondWith(
      caches.match(request).then(
        (hit) =>
          hit ||
          fetch(request).then((res) => {
            if (res.ok) {
              const copy = res.clone();
              caches.open(ASSETS).then((cache) => cache.put(request, copy));
            }
            return res;
          }),
      ),
    );
  }
});
