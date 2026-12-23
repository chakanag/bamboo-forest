import { describe, expect, it, vi } from "vitest";

import { ApiError, TOKEN_STORAGE_KEY, createApiClient } from "./api";
import {
  INVITE_STORAGE_KEY,
  InviteCancelled,
  askInviteCode,
  captureInviteFromUrl,
  createInvitePrompt,
} from "./invite";

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
    data,
  };
}

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const inviteRequired = () =>
  json(403, { detail: { code: "INVITE_REQUIRED", message: "초대 코드를 넣어 주세요." } });
const inviteInvalid = () =>
  json(403, { detail: { code: "INVITE_INVALID", message: "쓸 수 없는 초대 코드예요." } });
const humanRequired = () =>
  json(403, {
    detail: { code: "HUMAN_CHECK_REQUIRED", provider: "turnstile", site_key: "site-1", message: "확인" },
  });
const issued = (token = "anon-1") => json(201, { token, token_type: "bearer" });

const bodyOf = (call: unknown[]) => {
  const init = call[1] as RequestInit;
  return init.body ? JSON.parse(String(init.body)) : null;
};

describe("초대 코드로 토큰 받기", () => {
  it("코드를 요구하면 물어본 코드를 담아 다시 요청한다", async () => {
    const storage = memoryStorage();
    const invite = vi.fn().mockResolvedValue("STAR2026");
    const onTokenIssued = vi.fn();
    const fetchMock = vi.fn().mockResolvedValueOnce(inviteRequired()).mockResolvedValueOnce(issued());
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock, invite, onTokenIssued });

    await expect(api.ensureToken()).resolves.toBe("anon-1");
    expect(invite).toHaveBeenCalledWith({ code: "INVITE_REQUIRED", message: "초대 코드를 넣어 주세요." });
    expect(bodyOf(fetchMock.mock.calls[0])).toBeNull();
    expect(bodyOf(fetchMock.mock.calls[1])).toEqual({ invite_code: "STAR2026" });
    expect(storage.data.get(TOKEN_STORAGE_KEY)).toBe("anon-1");
    expect(onTokenIssued).toHaveBeenCalledTimes(1);
  });

  it("틀린 코드면 다시 묻는다", async () => {
    const invite = vi.fn().mockResolvedValueOnce("WRONG").mockResolvedValueOnce("RIGHT");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(inviteRequired())
      .mockResolvedValueOnce(inviteInvalid())
      .mockResolvedValueOnce(issued());
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock, invite });

    await expect(api.ensureToken()).resolves.toBe("anon-1");
    expect(invite.mock.calls[1][0].code).toBe("INVITE_INVALID");
    expect(bodyOf(fetchMock.mock.calls[2])).toEqual({ invite_code: "RIGHT" });
  });

  it("세 번 틀리면 그만 묻고 실패한다", async () => {
    const invite = vi.fn().mockResolvedValue("WRONG");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(inviteRequired())
      .mockImplementation(() => Promise.resolve(inviteInvalid()));
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock, invite });

    await expect(api.ensureToken()).rejects.toMatchObject({ code: "INVITE_INVALID" });
    expect(invite).toHaveBeenCalledTimes(3);
  });

  it("코드 입력을 취소하면 INVITE_CANCELLED로 실패한다", async () => {
    const invite = vi.fn().mockRejectedValue(new InviteCancelled());
    const fetchMock = vi.fn().mockResolvedValueOnce(inviteRequired());
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock, invite });

    const error = await api.ensureToken().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.code).toBe("INVITE_CANCELLED");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("코드를 물을 함수가 없으면 서버 거절을 그대로 낸다", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(inviteRequired());
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
    await expect(api.ensureToken()).rejects.toMatchObject({ code: "INVITE_REQUIRED", status: 403 });
  });

  it("사람 확인과 초대 코드를 함께 거친다 (코드가 없을 때는 확인 토큰을 다시 씀)", async () => {
    const humanCheck = vi.fn().mockResolvedValueOnce("cf-1").mockResolvedValueOnce("cf-2");
    const invite = vi.fn().mockResolvedValueOnce("WRONG").mockResolvedValueOnce("RIGHT");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(humanRequired()) // 확인 토큰 없음
      .mockResolvedValueOnce(inviteRequired()) // cf-1, 코드 없음 → cf-1은 아직 안 쓰임
      .mockResolvedValueOnce(inviteInvalid()) // cf-1 + WRONG → cf-1이 쓰임
      .mockResolvedValueOnce(humanRequired()) // 확인 토큰을 비웠으니 다시 요구
      .mockResolvedValueOnce(issued());
    const api = createApiClient({
      baseUrl: "http://api",
      storage: memoryStorage(),
      fetch: fetchMock,
      humanCheck,
      invite,
    });

    await expect(api.ensureToken()).resolves.toBe("anon-1");
    expect(bodyOf(fetchMock.mock.calls[1])).toEqual({ turnstile_token: "cf-1" });
    expect(bodyOf(fetchMock.mock.calls[2])).toEqual({ turnstile_token: "cf-1", invite_code: "WRONG" });
    expect(bodyOf(fetchMock.mock.calls[3])).toEqual({ invite_code: "RIGHT" });
    expect(bodyOf(fetchMock.mock.calls[4])).toEqual({ turnstile_token: "cf-2", invite_code: "RIGHT" });
  });
});

describe("초대 링크", () => {
  it("주소의 코드를 저장하고 주소창에서 지운다", () => {
    window.history.replaceState(null, "", "/star/abc?invite=STAR2026&x=1#top");
    const storage = memoryStorage();
    expect(captureInviteFromUrl(window, storage)).toBe("STAR2026");
    expect(storage.data.get(INVITE_STORAGE_KEY)).toBe("STAR2026");
    expect(window.location.pathname + window.location.search + window.location.hash).toBe("/star/abc?x=1#top");
  });

  it("코드가 없으면 아무것도 하지 않는다", () => {
    window.history.replaceState(null, "", "/");
    const storage = memoryStorage();
    expect(captureInviteFromUrl(window, storage)).toBeNull();
    expect(storage.data.size).toBe(0);
  });

  it("저장된 링크 코드를 처음 한 번 쓰고, 틀리면 지운 뒤 입력 창으로 묻는다", async () => {
    const storage = memoryStorage({ [INVITE_STORAGE_KEY]: "LINKCODE" });
    const ask = vi.fn().mockResolvedValue("TYPED");
    const prompt = createInvitePrompt(document, storage, ask);

    await expect(prompt({ code: "INVITE_REQUIRED", message: "m" })).resolves.toBe("LINKCODE");
    expect(ask).not.toHaveBeenCalled();
    await expect(prompt({ code: "INVITE_INVALID", message: "틀림" })).resolves.toBe("TYPED");
    expect(storage.data.has(INVITE_STORAGE_KEY)).toBe(false);
  });
});

describe("초대 코드 입력 창", () => {
  it("적은 코드를 돌려주고 창을 닫는다", async () => {
    const pending = askInviteCode(document, { code: "INVITE_REQUIRED", message: "코드를 넣어 주세요." });
    const input = document.querySelector<HTMLInputElement>(".invite-dialog input")!;
    input.value = "  star2026 ";
    document.querySelector<HTMLFormElement>(".invite-dialog")!.requestSubmit();
    await expect(pending).resolves.toBe("star2026");
    expect(document.querySelector(".invite-dialog")).toBeNull();
  });

  it("나중에를 누르면 취소된다", async () => {
    const pending = askInviteCode(document, { code: "INVITE_INVALID", message: "틀림" });
    expect(document.querySelector(".invite-dialog .notice.error")?.textContent).toBe("틀림");
    document.querySelector<HTMLButtonElement>(".invite-dialog button[type=button]")!.click();
    await expect(pending).rejects.toBeInstanceOf(InviteCancelled);
    expect(document.querySelector(".invite-overlay")).toBeNull();
  });
});
