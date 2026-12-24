import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, createApiClient, SESSION_STORAGE_KEY, TOKEN_STORAGE_KEY } from "./api";
import { createPasskey, fromBase64Url, passkeySupported, signWithPasskey, toBase64Url } from "./passkey";

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
    data,
  };
}

const json = (status: number, body: unknown) =>
  new Response(body === null ? null : JSON.stringify(body), { status });

const auth = (call: unknown[]) => new Headers((call[1] as RequestInit).headers).get("Authorization");
const body = (call: unknown[]) => JSON.parse(String((call[1] as RequestInit).body));

describe("가입과 로그인", () => {
  it("가입하면 익명 토큰 대신 세션을 저장하고, 그 뒤 요청은 세션으로 보낸다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "v1.old" });
    const changed = vi.fn();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, { ceremony_id: "c", public_key: { challenge: "AA" } }))
      .mockResolvedValueOnce(json(201, { token: "acc1.x", linked_device: true, recovery_code: "R" }))
      .mockResolvedValueOnce(json(201, { id: "s" }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock, onSessionChange: changed });

    await api.startPasskeySignup();
    const result = await api.finishPasskeySignup("c", { id: "k" });
    await api.createStar("안녕");

    expect(result.recovery_code).toBe("R");
    expect(auth(fetchMock.mock.calls[0])).toBe("Bearer v1.old");
    expect(auth(fetchMock.mock.calls[1])).toBe("Bearer v1.old");
    expect(auth(fetchMock.mock.calls[2])).toBe("Bearer acc1.x");
    expect(storage.data.has(TOKEN_STORAGE_KEY)).toBe(false);
    expect(storage.data.get(SESSION_STORAGE_KEY)).toBe("acc1.x");
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it("가입하기 전에 익명 토큰이 없으면 먼저 받고, 옛 토큰이면 새로 받는다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "v1.stale" });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(401, { detail: "익명 토큰이 필요해요." }))
      .mockResolvedValueOnce(json(201, { token: "v1.new" }))
      .mockResolvedValueOnce(json(200, { recovery_code: "R" }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });
    expect((await api.startCodeSignup()).recovery_code).toBe("R");
    expect(auth(fetchMock.mock.calls[2])).toBe("Bearer v1.new");
  });

  it("이 기기를 잇지 않고 로그인하면 익명 토큰을 남겨, 로그아웃한 뒤 다시 쓴다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "v1.mine" });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, { token: "acc1.x", linked_device: false }))
      .mockResolvedValueOnce(json(204, null))
      .mockResolvedValueOnce(json(200, { stars: [], stories: [], has_account: false }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });
    await api.codeLogin("CODE", false);
    expect(body(fetchMock.mock.calls[0])).toEqual({ recovery_code: "CODE", link_device: false });
    await api.logout();
    expect(api.isSignedIn()).toBe(false);
    await api.myStars();
    expect(auth(fetchMock.mock.calls[2])).toBe("Bearer v1.mine");
  });

  it("틀린 복구 코드면 이 기기의 상태를 바꾸지 않는다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "v1.mine" });
    const fetchMock = vi
      .fn()
      .mockResolvedValue(json(400, { detail: { code: "CODE_FAILED", message: "복구 코드가 맞지 않아요." } }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });
    await expect(api.codeLogin("X", true)).rejects.toMatchObject({ code: "CODE_FAILED" });
    expect(Object.fromEntries(storage.data)).toEqual({ [TOKEN_STORAGE_KEY]: "v1.mine" });
  });
});

describe("로그인이 풀렸을 때", () => {
  const expired = () => json(401, { detail: { code: "SESSION_EXPIRED", message: "로그인이 풀렸어요." } });

  it("글쓰기는 새 익명 ID로 몰래 올리지 않고 알려 준다", async () => {
    const storage = memoryStorage({ [SESSION_STORAGE_KEY]: "acc1.dead" });
    const fetchMock = vi.fn().mockResolvedValue(expired());
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });
    const error = await api.createStar("안녕").catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.code).toBe("SESSION_EXPIRED");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(api.isSignedIn()).toBe(false);
  });

  it("읽기는 토큰 없이 이어서 보여 준다", async () => {
    const storage = memoryStorage({ [SESSION_STORAGE_KEY]: "acc1.dead" });
    const fetchMock = vi.fn().mockResolvedValueOnce(expired()).mockResolvedValueOnce(json(200, { id: "s" }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });
    await api.getStar("s");
    expect(auth(fetchMock.mock.calls[1])).toBeNull();
  });

  it("서버에 닿지 못하면 로그아웃한 척하지 않는다", async () => {
    const storage = memoryStorage({ [SESSION_STORAGE_KEY]: "acc1.x" });
    const api = createApiClient({
      baseUrl: "http://api",
      storage,
      fetch: vi.fn().mockRejectedValue(new TypeError("network")),
    });
    await expect(api.logout()).rejects.toBeInstanceOf(ApiError);
    expect(api.isSignedIn()).toBe(true);
  });
});

it("이 기기에서 쓴 적이 없으면 토큰을 만들지 않고 빈 목록을 보여 준다", async () => {
  const fetchMock = vi.fn();
  const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
  expect((await api.myStars()).stars).toEqual([]);
  expect(fetchMock).not.toHaveBeenCalled();
});

describe("패스키 변환", () => {
  afterEach(() => vi.unstubAllGlobals());
  const buf = (...n: number[]) => new Uint8Array(n).buffer;

  it("base64url을 바이트로 바꿨다가 되돌린다", () => {
    const all = new Uint8Array(256).map((_, i) => i);
    const text = toBase64Url(all.buffer);
    expect(text).not.toMatch(/[+/=]/);
    expect([...fromBase64Url(text)]).toEqual([...all]);
  });

  it("브라우저에는 바이트로 넘기고 서버에는 글자로 돌려준다", async () => {
    const create = vi.fn().mockResolvedValue({
      id: "AQI",
      rawId: buf(1, 2),
      type: "public-key",
      response: { clientDataJSON: buf(3), attestationObject: buf(4) },
    });
    const get = vi.fn().mockResolvedValue({
      id: "AQI",
      rawId: buf(1, 2),
      type: "public-key",
      response: { clientDataJSON: buf(3), authenticatorData: buf(4), signature: buf(5), userHandle: null },
    });
    vi.stubGlobal("navigator", { credentials: { create, get } });
    const made = await createPasskey({
      challenge: "AAE",
      user: { id: "AgM", name: "n", displayName: "n" },
      excludeCredentials: [{ id: "BA", type: "public-key" }],
    });
    const options = create.mock.calls[0][0].publicKey;
    expect([...options.challenge]).toEqual([0, 1]);
    expect([...options.user.id]).toEqual([2, 3]);
    expect([...options.excludeCredentials[0].id]).toEqual([4]);
    expect(made).toMatchObject({ rawId: "AQI", response: { clientDataJSON: "Aw", attestationObject: "BA" } });
    const signed = await signWithPasskey({ challenge: "AAE" });
    expect(signed).toMatchObject({ response: { signature: "BQ", userHandle: null } });
  });

  it("창을 닫은 것과 못 쓰는 브라우저를 구분해 알려 준다", async () => {
    const get = vi.fn().mockRejectedValueOnce(new DOMException("x", "NotAllowedError"));
    vi.stubGlobal("navigator", { credentials: { get } });
    await expect(signWithPasskey({ challenge: "AAE" })).rejects.toMatchObject({ cancelled: true });
    get.mockRejectedValueOnce(new DOMException("x", "SecurityError"));
    await expect(signWithPasskey({ challenge: "AAE" })).rejects.toMatchObject({ cancelled: false });
    expect(await passkeySupported()).toBe(false);
  });
});
