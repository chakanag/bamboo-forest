/**
 * 클로즈드 베타 초대 코드
 *
 * 서버가 익명 토큰을 줄 때 초대 코드를 요구하면(403 INVITE_REQUIRED / INVITE_INVALID)
 * 이 모듈이 코드를 구해 옵니다.
 *
 * 1. 초대 링크(https://salstar.app/?invite=CODE)로 들어왔으면 그 코드를 먼저 씁니다.
 *    링크의 코드는 기기에 잠깐 저장하고, 주소창에서는 바로 지웁니다(화면 공유·캡처에 안 남게).
 * 2. 없거나 맞지 않으면 화면에 작은 입력 창을 띄워 물어봅니다.
 *
 * 토큰을 받고 나면 저장해 둔 코드는 지웁니다. 코드를 다시 쓸 일이 없습니다.
 */

import type { TokenStorage } from "./api";

export const INVITE_STORAGE_KEY = "salstar.invite-code";
export const INVITE_PARAM = "invite";

export interface InviteRequest {
  /** INVITE_REQUIRED(처음 묻기) 또는 INVITE_INVALID(코드가 틀림) */
  code: string;
  message: string;
}

/** 초대 코드를 돌려주는 함수. 사용자가 취소하면 InviteCancelled로 거절합니다. */
export type InvitePrompt = (request: InviteRequest) => Promise<string>;

export class InviteCancelled extends Error {
  constructor(message = "초대 코드를 넣지 않았어요. 둘러보기는 계속할 수 있어요.") {
    super(message);
    this.name = "InviteCancelled";
  }
}

function safeGet(storage: TokenStorage | null, key: string): string | null {
  try {
    return storage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function safeSet(storage: TokenStorage | null, key: string, value: string | null) {
  try {
    if (value) storage?.setItem(key, value);
    else storage?.removeItem(key);
  } catch {
    // 저장이 안 되는 브라우저: 링크 코드는 이번 화면에서만 씁니다.
  }
}

/**
 * 주소의 ?invite=CODE를 꺼내 저장하고, 주소창에서는 지웁니다.
 * 꺼낸 코드를 돌려줍니다(없으면 null).
 */
export function captureInviteFromUrl(win: Window, storage: TokenStorage | null): string | null {
  let url: URL;
  try {
    url = new URL(win.location.href);
  } catch {
    return null;
  }
  const code = url.searchParams.get(INVITE_PARAM)?.trim();
  if (!code) return null;
  const value = code.slice(0, 64);
  safeSet(storage, INVITE_STORAGE_KEY, value);
  url.searchParams.delete(INVITE_PARAM);
  try {
    win.history.replaceState(win.history.state, "", url.pathname + url.search + url.hash);
  } catch {
    // 주소를 못 바꿔도 코드는 이미 저장했습니다.
  }
  return value;
}

export function forgetInvite(storage: TokenStorage | null) {
  safeSet(storage, INVITE_STORAGE_KEY, null);
}

/** 화면에 초대 코드 입력 창을 띄웁니다. */
export function askInviteCode(doc: Document, request: InviteRequest): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    const overlay = doc.createElement("div");
    overlay.className = "overlay invite-overlay";
    const form = doc.createElement("form");
    form.className = "composer invite-dialog";
    form.setAttribute("role", "dialog");
    form.setAttribute("aria-modal", "true");
    form.setAttribute("aria-labelledby", "invite-title");

    const title = doc.createElement("h2");
    title.id = "invite-title";
    title.textContent = "초대 코드";
    const text = doc.createElement("p");
    text.className = request.code === "INVITE_INVALID" ? "notice error" : "muted";
    text.textContent = request.message;
    const input = doc.createElement("input");
    input.name = "invite";
    input.autocomplete = "off";
    input.setAttribute("autocapitalize", "characters");
    input.maxLength = 64;
    input.placeholder = "예: STAR2026";
    input.setAttribute("aria-label", "초대 코드");

    const actions = doc.createElement("div");
    actions.className = "actions";
    const cancel = doc.createElement("button");
    cancel.type = "button";
    cancel.textContent = "나중에";
    const submit = doc.createElement("button");
    submit.type = "submit";
    submit.className = "primary";
    submit.textContent = "들어가기";
    actions.append(cancel, submit);
    form.append(title, text, input, actions);
    overlay.append(form);
    doc.body.appendChild(overlay);
    input.focus();

    const close = () => {
      doc.removeEventListener("keydown", onKey);
      overlay.remove();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        close();
        reject(new InviteCancelled());
      }
    };
    doc.addEventListener("keydown", onKey);
    cancel.addEventListener("click", () => {
      close();
      reject(new InviteCancelled());
    });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const value = input.value.trim();
      if (!value) {
        input.focus();
        return;
      }
      close();
      resolve(value);
    });
  });
}

/**
 * 브라우저용 초대 코드 함수: 저장된 링크 코드가 있으면 처음 한 번은 그것을 쓰고,
 * 그다음부터는 입력 창으로 묻습니다.
 */
export function createInvitePrompt(
  doc: Document,
  storage: TokenStorage | null,
  ask: (request: InviteRequest) => Promise<string> = (r) => askInviteCode(doc, r),
): InvitePrompt {
  let triedStored = false;
  return async (request) => {
    if (!triedStored) {
      triedStored = true;
      const stored = safeGet(storage, INVITE_STORAGE_KEY);
      if (stored && request.code === "INVITE_REQUIRED") return stored;
    }
    if (request.code === "INVITE_INVALID") forgetInvite(storage);
    return ask(request);
  };
}
