/**
 * 사람 확인 (Cloudflare Turnstile)
 *
 * 서버가 익명 토큰을 줄 때 사람 확인을 요구하면(403 HUMAN_CHECK_REQUIRED + site_key),
 * 이 모듈이 Turnstile 위젯을 띄워 일회용 응답 토큰을 받아 옵니다.
 *
 * - 사이트 키는 서버가 알려 주므로 웹에 따로 설정할 것이 없습니다.
 * - 위젯은 "필요할 때만 보이기"로 띄웁니다. 대부분은 화면에 아무것도 안 뜨고 지나가요.
 * - 스크립트는 처음 필요할 때 한 번만 불러옵니다(서버가 확인을 끈 동안은 전혀 안 불러옴).
 */

export const TURNSTILE_SCRIPT_URL =
  "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
const CHECK_TIMEOUT_MS = 120_000;

interface TurnstileRenderOptions {
  sitekey: string;
  action?: string;
  appearance?: "always" | "execute" | "interaction-only";
  language?: string;
  theme?: "light" | "dark" | "auto";
  callback?(token: string): void;
  "error-callback"?(code?: string): void;
  "expired-callback"?(): void;
  "timeout-callback"?(): void;
  "before-interactive-callback"?(): void;
  "after-interactive-callback"?(): void;
}

export interface TurnstileApi {
  render(container: HTMLElement, options: TurnstileRenderOptions): string | undefined;
  remove(widgetId: string): void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

/** 사이트 키를 받아 사람 확인 응답 토큰을 돌려주는 함수 */
export type HumanCheck = (siteKey: string) => Promise<string>;

export class HumanCheckError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "HumanCheckError";
  }
}

let scriptPromise: Promise<TurnstileApi> | null = null;

/** Turnstile 스크립트를 한 번만 불러옵니다. */
export function loadTurnstile(doc: Document = document): Promise<TurnstileApi> {
  const win = doc.defaultView as Window | null;
  if (win?.turnstile) return Promise.resolve(win.turnstile);
  if (scriptPromise) return scriptPromise;
  scriptPromise = new Promise<TurnstileApi>((resolve, reject) => {
    const script = doc.createElement("script");
    script.src = TURNSTILE_SCRIPT_URL;
    script.async = true;
    script.defer = true;
    script.onload = () => {
      if (win?.turnstile) resolve(win.turnstile);
      else reject(new HumanCheckError("사람 확인 도구를 불러오지 못했어요."));
    };
    script.onerror = () => reject(new HumanCheckError("사람 확인 도구를 불러오지 못했어요."));
    doc.head.appendChild(script);
  }).catch((e) => {
    scriptPromise = null; // 다음에 다시 시도할 수 있게
    throw e;
  });
  return scriptPromise;
}

/** 테스트에서 불러온 상태를 지울 때 씁니다. */
export function resetTurnstileLoader() {
  scriptPromise = null;
}

/**
 * 브라우저용 사람 확인: 화면 아래에 작은 카드를 띄우고 그 안에 위젯을 그립니다.
 * 확인이 끝나거나 실패하면 카드를 치웁니다.
 */
export function createTurnstileCheck(doc: Document = document): HumanCheck {
  let running: Promise<string> | null = null;

  return (siteKey: string) => {
    if (running) return running;
    running = (async () => {
      const turnstile = await loadTurnstile(doc);
      const card = doc.createElement("div");
      card.className = "human-check";
      card.setAttribute("role", "dialog");
      card.setAttribute("aria-live", "polite");
      card.setAttribute("aria-label", "사람 확인");
      const text = doc.createElement("p");
      text.textContent = "사람인지 확인하는 중이에요…";
      const slot = doc.createElement("div");
      card.append(text, slot);
      doc.body.appendChild(card);

      let widgetId: string | undefined;
      try {
        return await new Promise<string>((resolve, reject) => {
          const timer = setTimeout(
            () => reject(new HumanCheckError("사람 확인이 너무 오래 걸려요. 다시 시도해 주세요.")),
            CHECK_TIMEOUT_MS,
          );
          const done = (fn: () => void) => {
            clearTimeout(timer);
            fn();
          };
          widgetId = turnstile.render(slot, {
            sitekey: siteKey,
            action: "anon_token",
            appearance: "interaction-only",
            language: "ko",
            theme: "dark",
            callback: (token) => done(() => resolve(token)),
            "error-callback": () =>
              done(() => reject(new HumanCheckError("사람 확인에 실패했어요. 다시 시도해 주세요."))),
            "expired-callback": () =>
              done(() => reject(new HumanCheckError("사람 확인 시간이 지났어요. 다시 시도해 주세요."))),
            "timeout-callback": () =>
              done(() => reject(new HumanCheckError("사람 확인 시간이 지났어요. 다시 시도해 주세요."))),
            "before-interactive-callback": () => {
              text.textContent = "사람인지 한 번만 확인할게요. 아래 상자를 눌러 주세요.";
              card.classList.add("interactive");
            },
          });
        });
      } finally {
        if (widgetId) {
          try {
            turnstile.remove(widgetId);
          } catch {
            // 이미 사라진 위젯
          }
        }
        card.remove();
      }
    })().finally(() => {
      running = null;
    });
    return running;
  };
}
