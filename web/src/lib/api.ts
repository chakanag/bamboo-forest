/**
 * SalStar(살별) API 클라이언트
 *
 * - 읽기(목록·상세)는 토큰 없이 됩니다. 토큰이 있으면 상세 조회가 1인 1회 조회로 셉니다.
 * - 쓰기·공감·신고는 익명 토큰이 필요해서, 없으면 먼저 받아 기기에 저장합니다.
 * - 저장된 토큰이 서버에서 거절되면(서버 키가 바뀐 경우 등) 버리고 새로 받아 한 번 다시 시도합니다.
 * - 서버가 토큰을 줄 때 사람 확인을 요구하면(403 HUMAN_CHECK_REQUIRED) 사람 확인을 거쳐 다시 요청합니다.
 * - 클로즈드 베타에서 초대 코드를 요구하면(403 INVITE_REQUIRED / INVITE_INVALID) 코드를 구해 다시 요청합니다.
 */

import { createTurnstileCheck, HumanCheckError, type HumanCheck } from "./humanCheck";
import {
  captureInviteFromUrl,
  createInvitePrompt,
  forgetInvite,
  InviteCancelled,
  type InvitePrompt,
} from "./invite";

import type {
  AnonToken,
  BetaInfo,
  Cosmos,
  CreatedReply,
  CreatedStar,
  LinkList,
  LinkResult,
  LinkSuggestion,
  ReplyList,
  ReplyReactResult,
  FeedbackKind,
  RejectReason,
  RecommendResult,
  ReportResult,
  Star,
  StarList,
} from "./types";

export const TOKEN_STORAGE_KEY = "bamboo-forest.anon-token";

type Auth = "none" | "optional" | "required";

export interface TokenStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** 429일 때 다시 시도할 수 있기까지 남은 초 */
    readonly retryAfter: number | null = null,
    /** 모더레이션으로 거절됐을 때 사유 */
    readonly reason: RejectReason | null = null,
    /** 서버가 detail.code로 알려 준 오류 종류 (HUMAN_CHECK_REQUIRED 등) */
    readonly code: string | null = null,
    /** 사람 확인이 필요할 때 위젯을 띄울 사이트 키 */
    readonly siteKey: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface ApiClientOptions {
  baseUrl: string;
  storage?: TokenStorage | null;
  fetch?: typeof fetch;
  /** 서버가 사람 확인을 요구할 때 응답 토큰을 받아 오는 함수 (없으면 확인 없이 실패) */
  humanCheck?: HumanCheck | null;
  /** 서버가 초대 코드를 요구할 때 코드를 받아 오는 함수 (없으면 코드 없이 실패) */
  invite?: InvitePrompt | null;
  /** 토큰을 받으면 불립니다 (저장해 둔 초대 코드 지우기 등) */
  onTokenIssued?: () => void;
}

const HUMAN_CHECK_ATTEMPTS = 2;
const INVITE_ATTEMPTS = 3;
const INVITE_CODES = new Set(["INVITE_REQUIRED", "INVITE_INVALID"]);

/** FastAPI 에러 본문에서 사람이 읽을 메시지를 꺼냅니다. */
export function errorMessage(body: unknown, status: number): string {
  if (body && typeof body === "object") {
    const b = body as Record<string, unknown>;
    if (typeof b.detail === "string") return b.detail;
    if (b.detail && typeof b.detail === "object" && !Array.isArray(b.detail)) {
      const d = b.detail as Record<string, unknown>;
      if (typeof d.message === "string") return d.message;
    }
    if (Array.isArray(b.detail) && b.detail.length > 0) {
      const first = b.detail[0] as Record<string, unknown>;
      if (typeof first?.msg === "string") return first.msg.replace(/^Value error, /, "");
    }
    if (typeof b.message === "string") return b.message;
  }
  if (status === 429) return "요청이 너무 많아요. 잠시 후 다시 시도해 주세요.";
  if (status >= 500) return "서버에 문제가 생겼어요. 잠시 후 다시 시도해 주세요.";
  return "요청을 처리하지 못했어요.";
}

/** detail이 객체이면 code와 site_key를 꺼냅니다. */
export function detailFields(body: unknown): { code: string | null; siteKey: string | null } {
  if (!body || typeof body !== "object") return { code: null, siteKey: null };
  const detail = (body as Record<string, unknown>).detail;
  if (!detail || typeof detail !== "object" || Array.isArray(detail)) return { code: null, siteKey: null };
  const d = detail as Record<string, unknown>;
  return {
    code: typeof d.code === "string" ? d.code : null,
    siteKey: typeof d.site_key === "string" && d.site_key ? d.site_key : null,
  };
}

/** 모더레이션 거절 응답이면 사유를 꺼냅니다. */
export function rejectReason(body: unknown): RejectReason | null {
  if (!body || typeof body !== "object") return null;
  const detail = (body as Record<string, unknown>).detail;
  if (!detail || typeof detail !== "object" || Array.isArray(detail)) return null;
  const d = detail as Record<string, unknown>;
  return d.code === "CONTENT_REJECTED" && typeof d.reason === "string"
    ? (d.reason as RejectReason)
    : null;
}

export function createApiClient({
  baseUrl,
  storage = null,
  fetch: fetchImpl,
  humanCheck = null,
  invite = null,
  onTokenIssued,
}: ApiClientOptions) {
  const root = baseUrl.replace(/\/+$/, "");
  const doFetch: typeof fetch = fetchImpl ?? ((...args) => globalThis.fetch(...args));
  let memoryToken: string | null = null;
  let pending: Promise<string> | null = null;

  function readToken(): string | null {
    try {
      return storage?.getItem(TOKEN_STORAGE_KEY) ?? memoryToken;
    } catch {
      return memoryToken;
    }
  }

  function writeToken(token: string | null) {
    memoryToken = token;
    try {
      if (token) storage?.setItem(TOKEN_STORAGE_KEY, token);
      else storage?.removeItem(TOKEN_STORAGE_KEY);
    } catch {
      // 사생활 보호 모드 등으로 저장이 안 되면 메모리에만 둡니다.
    }
  }

  async function raw(path: string, init: RequestInit, token: string | null): Promise<Response> {
    const headers = new Headers(init.headers);
    headers.set("Accept", "application/json");
    if (init.body) headers.set("Content-Type", "application/json");
    if (token) headers.set("Authorization", `Bearer ${token}`);
    try {
      return await doFetch(`${root}${path}`, { ...init, headers });
    } catch {
      throw new ApiError("서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.", 0);
    }
  }

  async function parse<T>(res: Response): Promise<T> {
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
      const retry = Number(res.headers.get("Retry-After"));
      const { code, siteKey } = detailFields(body);
      throw new ApiError(
        errorMessage(body, res.status),
        res.status,
        Number.isFinite(retry) && retry > 0 ? retry : null,
        rejectReason(body),
        code,
        siteKey,
      );
    }
    return body as T;
  }

  /** 저장된 익명 토큰을 돌려주고, 없으면 새로 받습니다. 동시에 여러 번 불려도 한 번만 받습니다. */
  async function ensureToken(): Promise<string> {
    const existing = readToken();
    if (existing) return existing;
    if (!pending) {
      pending = (async () => {
        const issue = async (turnstileToken?: string, inviteCode?: string) => {
          const body: Record<string, string> = {};
          if (turnstileToken) body.turnstile_token = turnstileToken;
          if (inviteCode) body.invite_code = inviteCode;
          return parse<AnonToken>(
            await raw(
              "/api/v1/auth/anonymous",
              Object.keys(body).length
                ? { method: "POST", body: JSON.stringify(body) }
                : { method: "POST" },
              null,
            ),
          );
        };
        // 사람 확인 응답 토큰은 한 번만 쓸 수 있습니다. 서버는 초대 코드가 없으면 확인 토큰을
        // 쓰지 않고 INVITE_REQUIRED를 주므로 그때는 같은 확인 토큰을 다시 보내고,
        // 코드가 틀렸을 때(INVITE_INVALID)는 확인 토큰이 쓰였으니 새로 받습니다.
        let checkToken: string | undefined;
        let inviteCode: string | undefined;
        let humanAttempts = 0;
        let inviteAttempts = 0;
        let issued: AnonToken;
        for (;;) {
          try {
            issued = await issue(checkToken, inviteCode);
            break;
          } catch (e) {
            if (!(e instanceof ApiError)) throw e;
            if (e.code === "HUMAN_CHECK_REQUIRED" && e.siteKey && humanCheck) {
              if (humanAttempts >= HUMAN_CHECK_ATTEMPTS) throw e;
              humanAttempts += 1;
              try {
                checkToken = await humanCheck(e.siteKey);
              } catch (checkError) {
                const message =
                  checkError instanceof HumanCheckError ? checkError.message : "사람 확인을 하지 못했어요.";
                throw new ApiError(message, 403, null, null, "HUMAN_CHECK_FAILED");
              }
              continue;
            }
            if (e.code && INVITE_CODES.has(e.code) && invite) {
              if (inviteAttempts >= INVITE_ATTEMPTS) throw e;
              inviteAttempts += 1;
              if (e.code === "INVITE_INVALID") checkToken = undefined;
              try {
                inviteCode = await invite({ code: e.code, message: e.message });
              } catch (inviteError) {
                const message =
                  inviteError instanceof InviteCancelled ? inviteError.message : "초대 코드를 확인하지 못했어요.";
                throw new ApiError(message, 403, null, null, "INVITE_CANCELLED");
              }
              continue;
            }
            throw e;
          }
        }
        writeToken(issued.token);
        onTokenIssued?.();
        return issued.token;
      })().finally(() => {
        pending = null;
      });
    }
    return pending;
  }

  async function request<T>(path: string, init: RequestInit = {}, auth: Auth = "none"): Promise<T> {
    let token: string | null = null;
    if (auth === "required") token = await ensureToken();
    else if (auth === "optional") token = readToken();

    let res = await raw(path, init, token);
    if (res.status === 401 && token) {
      // 저장된 토큰이 더는 맞지 않음: 버리고 새로 받아 한 번만 다시 시도
      writeToken(null);
      if (auth === "required") {
        token = await ensureToken();
        res = await raw(path, init, token);
      } else {
        res = await raw(path, init, null);
      }
    }
    return parse<T>(res);
  }

  const id = (postId: string) => encodeURIComponent(postId);

  return {
    ensureToken,
    hasToken: () => readToken() !== null,
    /** 실시간 이벤트(SSE) 주소. 토큰 없이 구독합니다. */
    streamUrl: () => `${root}/api/v1/stream`,
    forgetToken: () => writeToken(null),

    listActive: (page = 1, perPage = 100) =>
      request<StarList>(`/api/v1/posts/?page=${page}&per_page=${perPage}`),
    listPermanent: (page = 1, perPage = 100) =>
      request<StarList>(`/api/v1/posts/permanent?page=${page}&per_page=${perPage}`),
    /** 상세. 토큰이 있으면 1인 1회 조회로 셉니다. */
    getStar: (postId: string) => request<Star>(`/api/v1/posts/${id(postId)}`, {}, "optional"),
    /** 별 띄우기. 모더레이션에 걸리면 ApiError(reason 있음). */
    createStar: (content: string) =>
      request<CreatedStar>(
        "/api/v1/posts/",
        { method: "POST", body: JSON.stringify({ content, content_type: "text" }) },
        "required",
      ),
    recommend: (postId: string) =>
      request<RecommendResult>(`/api/v1/posts/${id(postId)}/recommend`, { method: "POST" }, "required"),
    report: (postId: string) =>
      request<ReportResult>(`/api/v1/posts/${id(postId)}/report`, { method: "POST" }, "required"),
    /** 별에 이어 쓴 이야기(행성) 목록 */
    listReplies: (postId: string) => request<ReplyList>(`/api/v1/posts/${id(postId)}/replies`),
    /** 이야기 쓰기. 모더레이션에 걸리면 ApiError(reason 있음). */
    createReply: (postId: string, content: string) =>
      request<CreatedReply>(
        `/api/v1/posts/${id(postId)}/replies`,
        { method: "POST", body: JSON.stringify({ content }) },
        "required",
      ),
    recommendReply: (postId: string, replyId: string) =>
      request<ReplyReactResult>(
        `/api/v1/posts/${id(postId)}/replies/${id(replyId)}/recommend`,
        { method: "POST" },
        "required",
      ),
    reportReply: (postId: string, replyId: string) =>
      request<ReplyReactResult>(
        `/api/v1/posts/${id(postId)}/replies/${id(replyId)}/report`,
        { method: "POST" },
        "required",
      ),
    /** 행성계의 선. 토큰이 있고 별지기면 주고받은 요청도 옵니다. */
    listLinks: (postId: string) =>
      request<LinkList>(`/api/v1/posts/${id(postId)}/links`, {}, "optional"),
    /** 이어 볼 만한 행성계 (비슷한 이야기 순) */
    linkSuggestions: (postId: string) =>
      request<{ star_id: string; suggestions: LinkSuggestion[] }>(
        `/api/v1/posts/${id(postId)}/links/suggestions`,
      ),
    /** 다른 행성계에 잇기 요청 (별지기만) */
    requestLink: (postId: string, targetId: string) =>
      request<LinkResult>(
        `/api/v1/posts/${id(postId)}/links`,
        { method: "POST", body: JSON.stringify({ target_id: targetId }) },
        "required",
      ),
    /** 받은 잇기 요청 받아들이기 (별지기만) */
    acceptLink: (postId: string, otherId: string) =>
      request<LinkResult>(
        `/api/v1/posts/${id(postId)}/links/${id(otherId)}/accept`,
        { method: "POST" },
        "required",
      ),
    /** 요청 거절·취소, 선 끊기 (별지기만) */
    removeLink: (postId: string, otherId: string) =>
      request<null>(`/api/v1/posts/${id(postId)}/links/${id(otherId)}`, { method: "DELETE" }, "required"),
    /** 우주 지도: 행성계 사이의 선과 은하 */
    cosmos: () => request<Cosmos>("/api/v1/cosmos"),
    /** 베타 설정 (초대 코드가 필요한지) */
    beta: () => request<BetaInfo>("/api/v1/auth/beta"),
    /** 의견 보내기 (버그 신고·제안). 익명 토큰이 필요합니다. */
    sendFeedback: (kind: FeedbackKind, message: string, page = "") =>
      request<{ id: number; message: string }>(
        "/api/v1/feedback",
        { method: "POST", body: JSON.stringify({ kind, message, page }) },
        "required",
      ),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

let browserClient: ApiClient | null = null;

/** 브라우저용 클라이언트 (토큰은 localStorage에 저장) */
export function getApi(): ApiClient {
  if (!browserClient) {
    const inBrowser = typeof window !== "undefined";
    const storage = inBrowser ? window.localStorage : null;
    if (inBrowser) captureInviteFromUrl(window, storage);
    browserClient = createApiClient({
      baseUrl: API_URL,
      storage,
      humanCheck: inBrowser ? createTurnstileCheck() : null,
      invite: inBrowser ? createInvitePrompt(document, storage) : null,
      onTokenIssued: () => forgetInvite(storage),
    });
  }
  return browserClient;
}
