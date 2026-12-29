import { describe, expect, it, vi } from "vitest";

import { ApiError, TOKEN_STORAGE_KEY } from "./api";
import {
  ADMIN_TOKEN_STORAGE_KEY,
  createAdminClient,
  describeEvent,
  starIdFromInput,
  starRefFromInput,
} from "./admin";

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

const session = { token: "adm1.x", name: "운영자", expires_at: "2026-12-18T12:00:00Z" };

describe("관리자 로그인", () => {
  it("비밀번호는 저장하지 않고 세션 토큰만 저장한다", async () => {
    const storage = memoryStorage();
    const fetchMock = vi.fn().mockResolvedValue(json(201, session));
    const admin = createAdminClient({ baseUrl: "http://api/", storage, fetch: fetchMock });

    const result = await admin.login("비밀번호-12자-이상", "운영자");

    expect(result).toEqual({ name: "운영자", expires_at: session.expires_at });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api/api/v1/admin/session");
    expect(new Headers(init.headers).get("Authorization")).toBeNull();
    expect(JSON.parse(init.body)).toEqual({ password: "비밀번호-12자-이상", name: "운영자" });
    expect([...storage.data.entries()]).toEqual([[ADMIN_TOKEN_STORAGE_KEY, "adm1.x"]]);
    expect(admin.hasSession()).toBe(true);
  });

  it("틀린 비밀번호는 서버 문구로 알려 준다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(401, { detail: "비밀번호가 맞지 않아요." }));
    const admin = createAdminClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
    await expect(admin.login("x", "a")).rejects.toMatchObject({ status: 401, message: "비밀번호가 맞지 않아요." });
    expect(admin.hasSession()).toBe(false);
  });

  it("로그인 전에는 요청을 보내지 않는다", async () => {
    const fetchMock = vi.fn();
    const admin = createAdminClient({ baseUrl: "http://api", storage: memoryStorage(), fetch: fetchMock });
    await expect(admin.listWords()).rejects.toBeInstanceOf(ApiError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("세션이 끝나면(401) 토큰을 버리고 알려 준다", async () => {
    const storage = memoryStorage({ [ADMIN_TOKEN_STORAGE_KEY]: "old" });
    const onSessionEnd = vi.fn();
    const fetchMock = vi.fn().mockResolvedValue(json(401, { detail: "관리자 로그인이 필요해요." }));
    const admin = createAdminClient({ baseUrl: "http://api", storage, fetch: fetchMock, onSessionEnd });

    await expect(admin.listWords()).rejects.toMatchObject({ status: 401 });
    expect(storage.data.has(ADMIN_TOKEN_STORAGE_KEY)).toBe(false);
    expect(onSessionEnd).toHaveBeenCalledOnce();
  });

  it("익명 토큰과 섞지 않는다", async () => {
    const storage = memoryStorage({ [TOKEN_STORAGE_KEY]: "anon", [ADMIN_TOKEN_STORAGE_KEY]: "adm" });
    const fetchMock = vi.fn().mockResolvedValue(json(200, { words: [], total: 0, page: 1, per_page: 50 }));
    const admin = createAdminClient({ baseUrl: "http://api", storage, fetch: fetchMock });
    await admin.listWords();
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("Authorization")).toBe("Bearer adm");
  });
});

describe("금칙어 요청", () => {
  function client() {
    const fetchMock = vi.fn().mockImplementation(async () => json(200, {}));
    const admin = createAdminClient({
      baseUrl: "http://api",
      storage: memoryStorage({ [ADMIN_TOKEN_STORAGE_KEY]: "adm" }),
      fetch: fetchMock,
    });
    return { admin, fetchMock };
  }

  it("목록 검색·필터·쪽", async () => {
    const { admin, fetchMock } = client();
    await admin.listWords({ q: " 나쁜 ", active: false, page: 2, perPage: 10 });
    const url = new URL(fetchMock.mock.calls[0][0]);
    expect(url.pathname).toBe("/api/v1/admin/blocked-words");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      q: "나쁜",
      active: "false",
      page: "2",
      per_page: "10",
    });
  });

  it("전체 보기에서는 active를 보내지 않는다", async () => {
    const { admin, fetchMock } = client();
    await admin.listWords({ active: null });
    expect(new URL(fetchMock.mock.calls[0][0]).searchParams.has("active")).toBe(false);
  });

  it("추가·수정·삭제·이력", async () => {
    const { admin, fetchMock } = client();
    await admin.createWord("나쁜말", "메모");
    await admin.updateWord(3, { active: false });
    await admin.deleteWord(3);
    await admin.history({ wordId: 3 });

    const calls = fetchMock.mock.calls.map(([url, init]) => [init.method ?? "GET", url, init.body]);
    expect(calls).toEqual([
      ["POST", "http://api/api/v1/admin/blocked-words", JSON.stringify({ word: "나쁜말", note: "메모", active: true })],
      ["PATCH", "http://api/api/v1/admin/blocked-words/3", JSON.stringify({ active: false })],
      ["DELETE", "http://api/api/v1/admin/blocked-words/3", undefined],
      ["GET", "http://api/api/v1/admin/blocked-words/history?page=1&per_page=30&word_id=3", undefined],
    ]);
  });

  it("쓰기 멈춤·목록·풀기", async () => {
    const { admin, fetchMock } = client();
    await admin.pauseAuthor("post_a", 7, "괴롭힘");
    await admin.listPauses();
    await admin.liftPause("pause_1");
    const calls = fetchMock.mock.calls.map(([url, init]) => [init.method ?? "GET", url, init.body]);
    expect(calls).toEqual([
      ["POST", "http://api/api/v1/admin/stars/post_a/pause-author", JSON.stringify({ days: 7, note: "괴롭힘" })],
      ["GET", "http://api/api/v1/admin/pauses", undefined],
      ["DELETE", "http://api/api/v1/admin/pauses/pause_1", undefined],
    ]);
  });

  it("중복(409)은 서버 문구 그대로", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(409, { detail: "같은 금칙어가 이미 있어요." }));
    const admin = createAdminClient({
      baseUrl: "http://api",
      storage: memoryStorage({ [ADMIN_TOKEN_STORAGE_KEY]: "adm" }),
      fetch: fetchMock,
    });
    await expect(admin.createWord("나쁜말")).rejects.toMatchObject({
      status: 409,
      message: "같은 금칙어가 이미 있어요.",
    });
  });
});

describe("이력 문장", () => {
  const base = { id: 1, word_id: 1, actor: "운영자", created_at: "2026-12-18T00:00:00Z" };
  const snap = (word: string, active = true, note = "") => ({ word, active, note });

  it.each([
    [{ action: "create", before: null, after: snap("나쁜말") }, '"나쁜말" 추가'],
    [{ action: "create", before: null, after: snap("나쁜말", false) }, '"나쁜말" 추가 (꺼진 상태)'],
    [{ action: "delete", before: snap("나쁜말"), after: null }, '"나쁜말" 삭제'],
    [{ action: "update", before: snap("나쁜말"), after: snap("나쁜말", false) }, '"나쁜말" 끔'],
    [{ action: "update", before: snap("a말"), after: snap("b말", true, "메모") }, '"a말" → "b말", 메모 바꿈'],
  ] as const)("%j", (event, expected) => {
    expect(describeEvent({ ...base, ...event })).toBe(expected);
  });
});

describe("별 지우기", () => {
  it("별 ID나 공유 링크에서 ID를 꺼낸다", () => {
    expect(starIdFromInput(" post_abc123 ")).toBe("post_abc123");
    expect(starIdFromInput("https://salstar.app/star/post_abc123")).toBe("post_abc123");
    expect(starIdFromInput("https://salstar.app/star/post_abc123?from=share#top")).toBe(
      "post_abc123",
    );
    expect(starIdFromInput("")).toBeNull();
    expect(starIdFromInput("post abc")).toBeNull();
    expect(starIdFromInput("https://salstar.app/star/../admin")).toBeNull();
  });

  it("관리자 토큰으로 별을 확인하고 지운다", async () => {
    const storage = memoryStorage({ [ADMIN_TOKEN_STORAGE_KEY]: "adm1.x" });
    const star = {
      id: "post_abc",
      content: "가려진 글",
      created_at: "2026-12-23T00:00:00Z",
      status: "blinded",
      location: "live",
      views: 1,
      recommendations: 0,
      reports: 50,
      score: 1,
      ttl_seconds: 100,
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, star))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const admin = createAdminClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    expect(await admin.getStar("post_abc")).toEqual(star);
    await admin.deleteStar("post_abc");

    const [getUrl, getInit] = fetchMock.mock.calls[0];
    expect(getUrl).toBe("http://api/api/v1/admin/stars/post_abc");
    expect(new Headers(getInit.headers).get("Authorization")).toBe("Bearer adm1.x");
    const [delUrl, delInit] = fetchMock.mock.calls[1];
    expect(delUrl).toBe("http://api/api/v1/admin/stars/post_abc");
    expect(delInit.method).toBe("DELETE");
  });
});


describe("별 목록에서 찾기", () => {
  it("공유 링크나 post_ ID만 별로 보고, 나머지는 본문 검색어로 쓴다", () => {
    expect(starRefFromInput("https://salstar.app/star/post_abc123")).toBe("post_abc123");
    expect(starRefFromInput("post_abc123")).toBe("post_abc123");
    expect(starRefFromInput("전화번호")).toBeNull();
    expect(starRefFromInput("hello")).toBeNull();
    expect(starRefFromInput("")).toBeNull();
  });

  it("조건을 쿼리로 보낸다", async () => {
    const storage = memoryStorage({ [ADMIN_TOKEN_STORAGE_KEY]: "adm1.x" });
    const fetchMock = vi
      .fn()
      .mockResolvedValue(json(200, { stars: [], total: 0, page: 2, per_page: 20 }));
    const admin = createAdminClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    await admin.listStars({ where: "permanent", q: " 비밀 ", reported: true, page: 2 });

    const url = new URL(fetchMock.mock.calls[0][0]);
    expect(url.pathname).toBe("/api/v1/admin/stars");
    expect(url.searchParams.get("where")).toBe("permanent");
    expect(url.searchParams.get("q")).toBe("비밀");
    expect(url.searchParams.get("reported")).toBe("true");
    expect(url.searchParams.get("page")).toBe("2");
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("Authorization")).toBe(
      "Bearer adm1.x",
    );
  });

  it("기본은 살아 있는 별 전체", async () => {
    const storage = memoryStorage({ [ADMIN_TOKEN_STORAGE_KEY]: "adm1.x" });
    const fetchMock = vi
      .fn()
      .mockResolvedValue(json(200, { stars: [], total: 0, page: 1, per_page: 20 }));
    const admin = createAdminClient({ baseUrl: "http://api", storage, fetch: fetchMock });
    await admin.listStars();
    const url = new URL(fetchMock.mock.calls[0][0]);
    expect(url.searchParams.get("where")).toBe("live");
    expect(url.searchParams.has("q")).toBe(false);
    expect(url.searchParams.has("reported")).toBe(false);
  });
});
