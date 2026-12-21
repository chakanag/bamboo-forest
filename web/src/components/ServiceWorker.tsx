"use client";

import { useEffect } from "react";

/** 운영 빌드에서만 서비스 워커를 등록합니다 (개발 중에는 오래된 파일이 남지 않게 끔). */
export default function ServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return;
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {
      // 등록에 실패해도 사이트는 그대로 동작합니다.
    });
  }, []);
  return null;
}
