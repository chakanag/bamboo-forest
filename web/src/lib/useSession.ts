"use client";

import { useSyncExternalStore } from "react";

import { getApi, SESSION_EVENT, SESSION_STORAGE_KEY } from "./api";

function subscribe(onChange: () => void) {
  // 다른 탭에서 로그인·로그아웃한 것은 storage 이벤트로 압니다.
  const onStorage = (e: StorageEvent) => {
    if (e.key === null || e.key === SESSION_STORAGE_KEY) onChange();
  };
  window.addEventListener(SESSION_EVENT, onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(SESSION_EVENT, onChange);
    window.removeEventListener("storage", onStorage);
  };
}

/** 이 브라우저가 로그인한 상태인지. 서버에서 그릴 때는 null(아직 모름)입니다. */
export function useSession(): boolean | null {
  return useSyncExternalStore<boolean | null>(
    subscribe,
    () => getApi().isSignedIn(),
    () => null,
  );
}
