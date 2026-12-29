/**
 * 관리자 API 클라이언트 (금칙어 관리, 별 지우기, 베타: 초대 코드·의견·지표)
 *
 * - 관리자 비밀번호로 로그인해 받은 세션 토큰만 sessionStorage에 둡니다.
 *   비밀번호는 어디에도 저장하지 않고, 탭을 닫으면 세션도 브라우저에서 사라집니다.
 * - 서버가 401을 주면(만료, 비밀번호 변경 등) 토큰을 버리고 다시 로그인하게 합니다.
 * - 익명 토큰과는 따로 다룹니다. 관리자 토큰을 일반 API에 보내지 않습니다.
 */

import { ApiError, errorMessage, type TokenStorage } from "./api";

export const ADMIN_TOKEN_STORAGE_KEY = "bamboo-forest.admin-token";

export interface AdminSession {
  name: string;
  expires_at: string;
}

export interface BlockedWord {
  id: number;
  word: string;
  normalized: string;
  active: boolean;
  note: string;
  created_at: string;
  updated_at: string;
  created_by: string;
  updated_by: string;
}

export interface BlockedWordList {
  words: BlockedWord[];
  total: number;
  page: number;
  per_page: number;
}

export interface BlockedWordSnapshot {
  word: string;
  active: boolean;
  note: string;
}

export interface BlockedWordEvent {
  id: number;
  word_id: number;
  action: "create" | "update" | "delete";
  actor: string;
  before: BlockedWordSnapshot | null;
  after: BlockedWordSnapshot | null;
  created_at: string;
}

export interface BlockedWordEventList {
  events: BlockedWordEvent[];
  total: number;
  page: number;
  per_page: number;
}

/** 관리자가 보는 별 (블라인드돼도 본문이 보임) */
export interface AdminStar {
  id: string;
  content: string;
  created_at: string;
  status: string;
  location: "live" | "permanent";
  views: number;
  recommendations: number;
  reports: number;
  score: number;
  ttl_seconds: number;
}

export interface AdminReply {
  id: string;
  star_id: string;
  content: string;
  created_at: string;
  reports: number;
  status: string;
}

/** 걸려 있는 쓰기 멈춤. 누구인지는 서버가 알려 주지 않습니다. */
export interface AuthorPause {
  id: string;
  note: string;
  by: string;
  created_at: string;
  until: string;
}

export type PauseDays = 1 | 7 | 30;

export interface AdminStarList {
  stars: AdminStar[];
  total: number;
  page: number;
  per_page: number;
}

export interface StarQuery {
  where?: "live" | "permanent";
  q?: string;
  reported?: boolean;
  page?: number;
  perPage?: number;
}

/** 초대 코드 */
export interface Invite {
  id: number;
  code: string;
  note: string;
  /** 0이면 무제한 */
  max_uses: number;
  uses: number;
  active: boolean;
  expires_at: string | null;
  created_at: string;
  created_by: string;
}

export interface InviteInput {
  code?: string;
  note?: string;
  max_uses?: number;
  expires_at?: string | null;
}

export interface InviteChanges {
  note?: string;
  max_uses?: number;
  active?: boolean;
  expires_at?: string;
  clear_expires_at?: boolean;
}

export interface FeedbackItem {
  id: number;
  kind: "bug" | "idea" | "other";
  message: string;
  page: string;
  status: "new" | "done";
  created_at: string;
}

export interface FeedbackList {
  items: FeedbackItem[];
  total: number;
  page: number;
  per_page: number;
}

export interface MetricsDay {
  date: string;
  active: number;
  new_devices: number;
  invites_used: number;
  stars: number;
  views: number;
  recommends: number;
  reports: number;
  permanent: number;
  faded: number;
  feedback: number;
  errors: number;
}

export interface MetricsSummary {
  days: MetricsDay[];
  weekly_active: number;
  totals: Record<string, number>;
  recent_errors: { at: string; method: string; path: string; kind: string }[];
}

const STAR_ID = /^[A-Za-z0-9_-]{1,64}$/;

/** 초대 코드 상태를 한 단어로 */
export function inviteState(invite: Invite, now: Date = new Date()): "쓸 수 있음" | "꺼짐" | "만료" | "다 씀" {
  if (!invite.active) return "꺼짐";
  if (invite.expires_at && new Date(invite.expires_at).getTime() <= now.getTime()) return "만료";
  if (invite.max_uses > 0 && invite.uses >= invite.max_uses) return "다 씀";
  return "쓸 수 있음";
}

/** 초대 링크 (주소창에서 바로 들어올 수 있게) */
export function inviteLink(siteUrl: string, code: string): string {
  return `${siteUrl.replace(/\/+$/, "")}/?invite=${encodeURIComponent(code)}`;
}

/**
 * 별 ID나 공유 링크(…/star/post_abc)에서 별 ID를 꺼냅니다. 알아볼 수 없으면 null.
 */
export function starIdFromInput(input: string): string | null {
  const text = input.trim();
  if (!text) return null;
  const fromLink = text.match(/\/star\/([^/?#\s]+)/);
  let candidate = text;
  if (fromLink) {
    try {
      candidate = decodeURIComponent(fromLink[1]);
    } catch {
      return null;
    }
  }
  return STAR_ID.test(candidate) ? candidate : null;
}

/**
 * 입력이 별을 가리키는 값(공유 링크나 post_로 시작하는 ID)이면 그 ID를, 아니면 null.
 * null이면 입력을 본문 검색어로 씁니다.
 */
export function starRefFromInput(input: string): string | null {
  const text = input.trim();
  if (!text.includes("/star/") && !/^post_[0-9a-f]+$/i.test(text)) return null;
  return starIdFromInput(text);
}

export interface WordQuery {
  q?: string;
  active?: boolean | null;
  page?: number;
  perPage?: number;
}

export interface WordChanges {
  word?: string;
  note?: string;
  active?: boolean;
}

export interface AdminClientOptions {
  baseUrl: string;
  storage?: TokenStorage | null;
  fetch?: typeof fetch;
  /** 세션이 끝났을 때(401) 알려 줍니다. */
  onSessionEnd?: () => void;
}

export function createAdminClient({
  baseUrl,
  storage = null,
  fetch: fetchImpl,
  onSessionEnd,
}: AdminClientOptions) {
  const root = baseUrl.replace(/\/+$/, "");
  const doFetch: typeof fetch = fetchImpl ?? ((...args) => globalThis.fetch(...args));
  let memoryToken: string | null = null;

  function readToken(): string | null {
    try {
      return storage?.getItem(ADMIN_TOKEN_STORAGE_KEY) ?? memoryToken;
    } catch {
      return memoryToken;
    }
  }

  function writeToken(token: string | null) {
    memoryToken = token;
    try {
      if (token) storage?.setItem(ADMIN_TOKEN_STORAGE_KEY, token);
      else storage?.removeItem(ADMIN_TOKEN_STORAGE_KEY);
    } catch {
      // 저장이 안 되면 메모리에만 둡니다.
    }
  }

  async function request<T>(path: string, init: RequestInit = {}, withToken = true): Promise<T> {
    const headers = new Headers(init.headers);
    headers.set("Accept", "application/json");
    if (init.body) headers.set("Content-Type", "application/json");
    const token = withToken ? readToken() : null;
    if (withToken) {
      if (!token) throw new ApiError("관리자 로그인이 필요해요.", 401);
      headers.set("Authorization", `Bearer ${token}`);
    }
    let res: Response;
    try {
      res = await doFetch(`${root}${path}`, { ...init, headers });
    } catch {
      throw new ApiError("서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.", 0);
    }
    const text = await res.text();
    let body: unknown = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        body = null;
      }
    }
    if (!res.ok) {
      if (res.status === 401 && withToken) {
        writeToken(null);
        onSessionEnd?.();
      }
      const retry = Number(res.headers.get("Retry-After"));
      throw new ApiError(
        errorMessage(body, res.status),
        res.status,
        Number.isFinite(retry) && retry > 0 ? retry : null,
      );
    }
    return body as T;
  }

  const starPath = (id: string) => `/api/v1/admin/stars/${encodeURIComponent(id)}`;
  const wordPath = (id: number) => `/api/v1/admin/blocked-words/${encodeURIComponent(String(id))}`;

  return {
    hasSession: () => readToken() !== null,

    async login(password: string, name: string): Promise<AdminSession> {
      const session = await request<AdminSession & { token: string }>(
        "/api/v1/admin/session",
        { method: "POST", body: JSON.stringify({ password, name }) },
        false,
      );
      writeToken(session.token);
      return { name: session.name, expires_at: session.expires_at };
    },

    logout: () => writeToken(null),

    /** 저장된 세션이 아직 유효한지 확인합니다. */
    session: () => request<AdminSession>("/api/v1/admin/session"),

    listWords({ q, active, page = 1, perPage = 50 }: WordQuery = {}) {
      const params = new URLSearchParams({ page: String(page), per_page: String(perPage) });
      if (q?.trim()) params.set("q", q.trim());
      if (active !== undefined && active !== null) params.set("active", String(active));
      return request<BlockedWordList>(`/api/v1/admin/blocked-words?${params}`);
    },

    createWord: (word: string, note = "", active = true) =>
      request<BlockedWord>("/api/v1/admin/blocked-words", {
        method: "POST",
        body: JSON.stringify({ word, note, active }),
      }),

    updateWord: (id: number, changes: WordChanges) =>
      request<BlockedWord>(wordPath(id), { method: "PATCH", body: JSON.stringify(changes) }),

    deleteWord: (id: number) => request<null>(wordPath(id), { method: "DELETE" }),

    getStar: (id: string) => request<AdminStar>(starPath(id)),

    listStars({ where = "live", q, reported = false, page = 1, perPage = 20 }: StarQuery = {}) {
      const params = new URLSearchParams({ where, page: String(page), per_page: String(perPage) });
      if (q?.trim()) params.set("q", q.trim());
      if (reported) params.set("reported", "true");
      return request<AdminStarList>(`/api/v1/admin/stars?${params}`);
    },

    /** 별을 본문과 반응 기록까지 지웁니다. 되돌릴 수 없습니다. */
    deleteStar: (id: string) => request<null>(starPath(id), { method: "DELETE" }),

    /** 이 별을 쓴 사람이 days일 동안 새 글을 쓰지 못하게 합니다. */
    pauseAuthor: (id: string, days: PauseDays, note = "") =>
      request<AuthorPause>(`${starPath(id)}/pause-author`, {
        method: "POST",
        body: JSON.stringify({ days, note }),
      }),

    listStories: (starId: string) => request<AdminReply[]>(`${starPath(starId)}/replies`),

    pauseStoryAuthor: (starId: string, storyId: string, days: PauseDays, note = "") =>
      request<AuthorPause>(
        `${starPath(starId)}/replies/${encodeURIComponent(storyId)}/pause-author`,
        { method: "POST", body: JSON.stringify({ days, note }) },
      ),

    listPauses: () => request<AuthorPause[]>("/api/v1/admin/pauses"),

    liftPause: (id: string) =>
      request<null>(`/api/v1/admin/pauses/${encodeURIComponent(id)}`, { method: "DELETE" }),

    listInvites: () => request<{ invites: Invite[] }>("/api/v1/admin/invites"),

    createInvite: (input: InviteInput) =>
      request<Invite>("/api/v1/admin/invites", { method: "POST", body: JSON.stringify(input) }),

    updateInvite: (id: number, changes: InviteChanges) =>
      request<Invite>(`/api/v1/admin/invites/${encodeURIComponent(String(id))}`, {
        method: "PATCH",
        body: JSON.stringify(changes),
      }),

    listFeedback({ status, page = 1, perPage = 30 }: { status?: "new" | "done" | null; page?: number; perPage?: number } = {}) {
      const params = new URLSearchParams({ page: String(page), per_page: String(perPage) });
      if (status) params.set("status", status);
      return request<FeedbackList>(`/api/v1/admin/feedback?${params}`);
    },

    setFeedbackStatus: (id: number, status: "new" | "done") =>
      request<FeedbackItem>(`/api/v1/admin/feedback/${encodeURIComponent(String(id))}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      }),

    deleteFeedback: (id: number) =>
      request<null>(`/api/v1/admin/feedback/${encodeURIComponent(String(id))}`, { method: "DELETE" }),

    metrics: (days = 14) => request<MetricsSummary>(`/api/v1/admin/metrics?days=${days}`),

    history({ wordId, page = 1, perPage = 30 }: { wordId?: number | null; page?: number; perPage?: number } = {}) {
      const params = new URLSearchParams({ page: String(page), per_page: String(perPage) });
      if (wordId !== undefined && wordId !== null) params.set("word_id", String(wordId));
      return request<BlockedWordEventList>(`/api/v1/admin/blocked-words/history?${params}`);
    },
  };
}

export type AdminClient = ReturnType<typeof createAdminClient>;

/** 이력 한 줄을 사람이 읽을 문장으로 */
export function describeEvent(event: BlockedWordEvent): string {
  const { action, before, after } = event;
  if (action === "create" && after) {
    return `"${after.word}" 추가${after.active ? "" : " (꺼진 상태)"}`;
  }
  if (action === "delete" && before) return `"${before.word}" 삭제`;
  if (action === "update" && before && after) {
    const parts: string[] = [];
    if (before.word !== after.word) parts.push(`"${before.word}" → "${after.word}"`);
    if (before.active !== after.active) parts.push(after.active ? "켬" : "끔");
    if (before.note !== after.note) parts.push("메모 바꿈");
    const subject = before.word !== after.word ? "" : `"${after.word}" `;
    return `${subject}${parts.join(", ") || "수정"}`;
  }
  return action;
}
