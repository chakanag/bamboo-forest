import { describe, expect, it, vi } from "vitest";

import { createAdminClient, inviteLink, inviteState, type Invite } from "./admin";
import { TOKEN_STORAGE_KEY, createApiClient } from "./api";

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const base: Invite = {
  id: 1,
  code: "STAR2026",
  note: "",
  max_uses: 0,
  uses: 0,
  active: true,
  expires_at: null,
  created_at: "2026-12-24T00:00:00Z",
  created_by: "운영자",
};

describe("초대 코드 상태", () => {
  const now = new Date("2026-12-24T12:00:00Z");
  it("쓸 수 있음, 꺼짐, 만료, 다 씀을 구분한다", () => {
    expect(inviteState(base, now)).toBe("쓸 수 있음");
    expect(inviteState({ ...base, active: false }, now)).toBe("꺼짐");
    expect(inviteState({ ...base, expires_at: "2026-12-24T11:00:00Z" }, now)).toBe("만료");
    expect(inviteState({ ...base, max_uses: 2, uses: 2 }, now)).toBe("다 씀");
    expect(inviteState({ ...base, max_uses: 0, uses: 99 }, now)).toBe("쓸 수 있음");
  });

  it("초대 링크를 만든다", () => {
    expect(inviteLink("https://salstar.app/", "STAR 1")).toBe("https://salstar.app/?invite=STAR%201");
  });
});

describe("베타 API", () => {
  it("의견을 토큰과 함께 보낸다", async () => {
    const storage = {
      getItem: () => "t1",
      setItem: () => undefined,
      removeItem: () => undefined,
    };
    const fetchMock = vi.fn().mockResolvedValue(json(201, { id: 3, message: "고마워요" }));
    const api = createApiClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    await expect(api.sendFeedback("bug", "별이 안 떠요", "/star/abc")).resolves.toEqual({ id: 3, message: "고마워요" });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api/api/v1/feedback");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer t1");
    expect(JSON.parse(init.body)).toEqual({ kind: "bug", message: "별이 안 떠요", page: "/star/abc" });
    expect(TOKEN_STORAGE_KEY).toBeTruthy();
  });

  it("베타 설정은 토큰 없이 읽는다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, { invite_required: true }));
    const api = createApiClient({ baseUrl: "http://api", fetch: fetchMock });
    await expect(api.beta()).resolves.toEqual({ invite_required: true });
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("Authorization")).toBeNull();
  });

  it("관리자 클라이언트가 초대 코드·의견·지표 주소를 부른다", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(json(200, {})));
    const storage = { getItem: () => "admin-t", setItem: () => undefined, removeItem: () => undefined };
    const admin = createAdminClient({ baseUrl: "http://api", storage, fetch: fetchMock });

    await admin.listInvites();
    await admin.createInvite({ note: "1차", max_uses: 20 });
    await admin.updateInvite(5, { active: false });
    await admin.listFeedback({ status: "new" });
    await admin.setFeedbackStatus(7, "done");
    await admin.deleteFeedback(7);
    await admin.metrics(7);

    const calls = fetchMock.mock.calls.map(([url, init]) => `${init.method ?? "GET"} ${url}`);
    expect(calls).toEqual([
      "GET http://api/api/v1/admin/invites",
      "POST http://api/api/v1/admin/invites",
      "PATCH http://api/api/v1/admin/invites/5",
      "GET http://api/api/v1/admin/feedback?page=1&per_page=30&status=new",
      "PATCH http://api/api/v1/admin/feedback/7",
      "DELETE http://api/api/v1/admin/feedback/7",
      "GET http://api/api/v1/admin/metrics?days=7",
    ]);
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("Authorization")).toBe("Bearer admin-t");
  });
});
