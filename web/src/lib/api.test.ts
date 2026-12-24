import { describe, expect, it, vi } from "vitest";

import { ApiError, TOKEN_STORAGE_KEY, createApiClient, errorMessage, rejectReason } from "./api";

function memoryStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
    removeItem: (k: string) => void data.delete(k),
    data,
  };
}

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

const star = {
  id: "abc",
  content_type: "text",
  content: "안녕",
  created_at: "2026-12-14T00:00:00Z",
  ttl_seconds: 600,
  expires_at: null,
  tags: [],
  views: 0,
  recommendations: 0,
  reports: 0,
  score: 0,
  brightness: 0,
  status: "active",
  planets: 0,
};

describe("익명 토큰", () => {
  it("쓰기 전에 토큰을 받아 저장하고 Bearer로 보낸다", async () => {
    const storage = memoryStorage();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(201, { token: "t1", token_type: "bearer" }))
      .mockResolvedValueOnce(json(201, star));
    const api = createApiClient({ baseUrl: "http://api/", storage, fetch: fetchMock });

    await api.createStar("안녕");

    expect(fetchMock.mock.calls[0][0]).toBe("http://api/api/v1/auth/anonymous");
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe("http://api/api/v1/posts/");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer t1");
    expect(JSON.parse(init.body)).toEqual({ content: "안녕", content_type: "text" });
    expect(storage.data.get(TOKEN_STORAGE_KEY)).toBe("t1");
  });

  it("동시에 여러 번 불러도 토큰은 한 번만 받는다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(201, { token: "t1", token_type: "bearer" }));
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
    const [a, b] = await Promise.all([api.ensureToken(), api.ensureToken()]);
    expect(a).toBe("t1");
    expect(b).toBe("t1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("저장된 토큰이 거절되면 새로 받아 한 번 다시 시도한다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "old" });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(401, { detail: "익명 토큰이 올바르지 않아요. 새로 받아 주세요." }))
      .mockResolvedValueOnce(json(201, { token: "new", token_type: "bearer" }))
      .mockResolvedValueOnce(json(200, { success: true, already_recommended: false, recommendations: 1 }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    const r = await api.recommend("abc");

    expect(r.success).toBe(true);
    expect(new Headers(fetchMock.mock.calls[2][1].headers).get("Authorization")).toBe("Bearer new");
    expect(storage.data.get(TOKEN_STORAGE_KEY)).toBe("new");
  });

  it("상세 조회는 토큰이 있을 때만 보내고, 없으면 그냥 읽는다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, star));
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
    await api.getStar("a/b");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api/api/v1/posts/a%2Fb");
    expect(new Headers(init.headers).has("Authorization")).toBe(false);
  });

  it("저장소를 못 쓰면 메모리에 토큰을 둔다", async () => {
    const broken = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
      removeItem: () => {
        throw new Error("blocked");
      },
    };
    const fetchMock = vi.fn().mockResolvedValue(json(201, { token: "t1", token_type: "bearer" }));
    const api = createApiClient({ baseUrl: "http://api", storage: broken, fetch: fetchMock });
    expect(await api.ensureToken()).toBe("t1");
    expect(await api.ensureToken()).toBe("t1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("에러", () => {
  it("429는 Retry-After 초를 함께 준다", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(201, { token: "t", token_type: "bearer" }))
      .mockResolvedValueOnce(
        json(429, { detail: "요청이 너무 많아요. 잠시 후 다시 시도해 주세요." }, { "Retry-After": "42" }),
      );
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
    const err = await api.createStar("x").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(429);
    expect(err.retryAfter).toBe(42);
  });

  it("연결 실패는 status 0으로 알려 준다", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    const api = createApiClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
    const err = await api.listActive().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
  });

  it("FastAPI 검증 에러에서 메시지를 꺼낸다", () => {
    expect(
      errorMessage({ detail: [{ msg: "Value error, 게시글 내용은 비워둘 수 없습니다." }] }, 422),
    ).toBe("게시글 내용은 비워둘 수 없습니다.");
    expect(errorMessage({ error: "X", message: "서버 내부 오류가 발생했습니다." }, 500)).toBe(
      "서버 내부 오류가 발생했습니다.",
    );
    expect(errorMessage(null, 503)).toContain("서버");
  });

  it("모더레이션 거절은 문구와 사유를 함께 알려 준다", async () => {
    const rejected = {
      detail: {
        code: "CONTENT_REJECTED",
        reason: "personal_info",
        message: "전화번호, 주민등록번호, 이메일 같은 개인정보는 별에 담을 수 없어요.",
      },
    };
    expect(rejectReason(rejected)).toBe("personal_info");
    expect(rejectReason({ detail: "다른 에러" })).toBeNull();
    expect(rejectReason(null)).toBeNull();

    const fetchMock = vi.fn().mockResolvedValueOnce(json(400, rejected));
    const api = createApiClient({
      baseUrl: "http://api",
      storage: memoryStorage({ [TOKEN_STORAGE_KEY]: "t1" }),
      fetch: fetchMock,
    });
    const err = await api.createStar("010-1234-5678").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(400);
    expect(err.reason).toBe("personal_info");
    expect(err.message).toContain("개인정보");
  });

  it("실시간 주소를 만든다", () => {
    const api = createApiClient({ baseUrl: "http://api/", storage: memoryStorage() });
    expect(api.streamUrl()).toBe("http://api/api/v1/stream");
  });
});

describe("행성계·은하 API", () => {
  it("이야기를 쓸 때 별 주소 아래로 내용만 보낸다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "t1" });
    const fetchMock = vi.fn().mockResolvedValue(json(201, { reply: {}, star: {}, became_system: false }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    await api.createReply("post_1", "이어 쓰는 이야기");

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api/api/v1/posts/post_1/replies");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ content: "이어 쓰는 이야기" });
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer t1");
  });

  it("잇기 요청·수락·끊기 주소", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "t1" });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, { state: "requested", newly_linked: false, message: null }))
      .mockResolvedValueOnce(json(200, { state: "linked", newly_linked: true, message: null }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    expect((await api.requestLink("a", "b")).state).toBe("requested");
    expect((await api.acceptLink("b", "a")).state).toBe("linked");
    expect(await api.removeLink("a", "b")).toBeNull();

    expect(fetchMock.mock.calls[0][0]).toBe("http://api/api/v1/posts/a/links");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ target_id: "b" });
    expect(fetchMock.mock.calls[1][0]).toBe("http://api/api/v1/posts/b/links/a/accept");
    expect(fetchMock.mock.calls[2][0]).toBe("http://api/api/v1/posts/a/links/b");
    expect(fetchMock.mock.calls[2][1].method).toBe("DELETE");
  });

  it("선 목록은 토큰이 있으면 함께 보내 별지기인지 알린다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "t1" });
    const fetchMock = vi
      .fn()
      .mockImplementation(async () => json(200, { star_id: "a", is_keeper: true, links: [] }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    await api.listLinks("a");
    await api.cosmos();

    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("Authorization")).toBe("Bearer t1");
    expect(fetchMock.mock.calls[1][0]).toBe("http://api/api/v1/cosmos");
    expect(new Headers(fetchMock.mock.calls[1][1].headers).has("Authorization")).toBe(false);
  });
});
