import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, TOKEN_STORAGE_KEY, createApiClient } from "./api";
import {
  HumanCheckError,
  TURNSTILE_SCRIPT_URL,
  createTurnstileCheck,
  loadTurnstile,
  resetTurnstileLoader,
  type TurnstileApi,
} from "./humanCheck";

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const required = (siteKey = "site-1") =>
  json(403, {
    detail: {
      code: "HUMAN_CHECK_REQUIRED",
      provider: "turnstile",
      site_key: siteKey,
      message: "사람인지 한 번만 확인할게요.",
    },
  });

function memoryStorage() {
  const data = new Map<string, string>();
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
    data,
  };
}

describe("토큰 발급과 사람 확인", () => {
  it("서버가 확인을 요구하면 위젯 토큰을 받아 다시 요청한다", async () => {
    const storage = memoryStorage();
    const humanCheck = vi.fn().mockResolvedValue("cf-token");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(required("site-9"))
      .mockResolvedValueOnce(json(201, { token: "anon-1", token_type: "bearer" }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock, humanCheck });

    await expect(api.ensureToken()).resolves.toBe("anon-1");

    expect(humanCheck).toHaveBeenCalledWith("site-9");
    const [, firstInit] = fetchMock.mock.calls[0];
    expect(firstInit.body).toBeUndefined();
    const [, secondInit] = fetchMock.mock.calls[1];
    expect(JSON.parse(secondInit.body)).toEqual({ turnstile_token: "cf-token" });
    expect(storage.data.get(TOKEN_STORAGE_KEY)).toBe("anon-1");
  });

  it("확인 토큰이 거절되면 위젯을 한 번 더 띄운다", async () => {
    const humanCheck = vi.fn().mockResolvedValueOnce("t1").mockResolvedValueOnce("t2");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(required())
      .mockResolvedValueOnce(required())
      .mockResolvedValueOnce(json(201, { token: "anon-2", token_type: "bearer" }));
    const api = createApiClient({ baseUrl: "http://api", fetch: fetchMock, humanCheck });

    await expect(api.ensureToken()).resolves.toBe("anon-2");
    expect(humanCheck).toHaveBeenCalledTimes(2);
  });

  it("두 번 다 거절되면 멈추고 알린다", async () => {
    const humanCheck = vi.fn().mockResolvedValue("t");
    const fetchMock = vi.fn().mockImplementation(async () => required());
    const api = createApiClient({ baseUrl: "http://api", fetch: fetchMock, humanCheck });

    const err = await api.ensureToken().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("HUMAN_CHECK_REQUIRED");
    expect(humanCheck).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("위젯이 실패하면 화면에 보여 줄 메시지로 바꾼다", async () => {
    const humanCheck = vi.fn().mockRejectedValue(new HumanCheckError("사람 확인에 실패했어요."));
    const fetchMock = vi.fn().mockResolvedValueOnce(required());
    const api = createApiClient({ baseUrl: "http://api", fetch: fetchMock, humanCheck });

    const err = await api.createStar("안녕").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("HUMAN_CHECK_FAILED");
    expect(err.message).toBe("사람 확인에 실패했어요.");
  });

  it("사람 확인 기능이 없으면 서버의 안내를 그대로 낸다", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(required());
    const api = createApiClient({ baseUrl: "http://api", fetch: fetchMock });

    const err = await api.ensureToken().catch((e) => e);
    expect(err.code).toBe("HUMAN_CHECK_REQUIRED");
    expect(err.siteKey).toBe("site-1");
    expect(err.message).toBe("사람인지 한 번만 확인할게요.");
  });

  it("확인이 꺼진 서버에서는 위젯을 부르지 않는다", async () => {
    const humanCheck = vi.fn();
    const fetchMock = vi.fn().mockResolvedValueOnce(json(201, { token: "t", token_type: "bearer" }));
    const api = createApiClient({ baseUrl: "http://api", fetch: fetchMock, humanCheck });

    await api.ensureToken();
    expect(humanCheck).not.toHaveBeenCalled();
  });
});

describe("Turnstile 위젯", () => {
  let rendered: Parameters<TurnstileApi["render"]>[1][];
  let removed: string[];

  beforeEach(() => {
    resetTurnstileLoader();
    rendered = [];
    removed = [];
    window.turnstile = {
      render: (_el, options) => {
        rendered.push(options);
        return `w${rendered.length}`;
      },
      remove: (id) => void removed.push(id),
    };
  });

  afterEach(() => {
    delete window.turnstile;
    document.body.innerHTML = "";
    document.head.innerHTML = "";
  });

  it("확인 카드를 띄우고, 토큰을 받으면 치운다", async () => {
    const check = createTurnstileCheck(document);
    const result = check("site-1");
    await vi.waitFor(() => expect(rendered).toHaveLength(1));
    expect(rendered[0].sitekey).toBe("site-1");
    expect(rendered[0].appearance).toBe("interaction-only");
    expect(document.querySelector(".human-check")).not.toBeNull();

    rendered[0]["before-interactive-callback"]?.();
    expect(document.querySelector(".human-check.interactive")).not.toBeNull();

    rendered[0].callback?.("token-xyz");
    await expect(result).resolves.toBe("token-xyz");
    expect(document.querySelector(".human-check")).toBeNull();
    expect(removed).toEqual(["w1"]);
  });

  it("위젯 오류는 HumanCheckError로 끝난다", async () => {
    const check = createTurnstileCheck(document);
    const result = check("site-1");
    await vi.waitFor(() => expect(rendered).toHaveLength(1));
    rendered[0]["error-callback"]?.("110200");
    await expect(result).rejects.toBeInstanceOf(HumanCheckError);
    expect(document.querySelector(".human-check")).toBeNull();
  });

  it("동시에 불러도 위젯은 하나만 띄운다", async () => {
    const check = createTurnstileCheck(document);
    const a = check("site-1");
    const b = check("site-1");
    expect(a).toBe(b);
    await vi.waitFor(() => expect(rendered).toHaveLength(1));
    rendered[0].callback?.("one");
    await expect(Promise.all([a, b])).resolves.toEqual(["one", "one"]);
  });

  it("스크립트가 없으면 한 번만 넣고, 실패하면 다음에 다시 시도한다", async () => {
    delete window.turnstile;
    const first = loadTurnstile(document);
    const again = loadTurnstile(document);
    expect(again).toBe(first);
    const scripts = document.head.querySelectorAll(`script[src="${TURNSTILE_SCRIPT_URL}"]`);
    expect(scripts).toHaveLength(1);
    (scripts[0] as HTMLScriptElement).onerror?.(new Event("error"));
    await expect(first).rejects.toBeInstanceOf(HumanCheckError);

    const retry = loadTurnstile(document);
    expect(retry).not.toBe(first);
    window.turnstile = { render: () => "w", remove: () => undefined };
    const all = document.head.querySelectorAll(`script[src="${TURNSTILE_SCRIPT_URL}"]`);
    (all[all.length - 1] as HTMLScriptElement).onload?.(new Event("load"));
    await expect(retry).resolves.toBe(window.turnstile);
  });
});
