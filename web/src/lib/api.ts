/**
 * SalStar(살별) API 클라이언트
 *
 * - 읽기(목록·상세)는 토큰 없이 됩니다. 토큰이 있으면 상세 조회가 1인 1회 조회로 셉니다.
 * - 쓰기·공감·신고는 익명 토큰이 필요해서, 없으면 먼저 받아 기기에 저장합니다.
 * - 저장된 토큰이 서버에서 거절되면(서버 키가 바뀐 경우 등) 버리고 새로 받아 한 번 다시 시도합니다.
 * - 서버가 토큰을 줄 때 사람 확인을 요구하면(403 HUMAN_CHECK_REQUIRED) 사람 확인을 거쳐 다시 요청합니다.
 */

import { createTurnstileCheck, HumanCheckError, type HumanCheck } from "./humanCheck";

import type {
  AnonToken,
  CreatedStar,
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
}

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
        const issue = async (turnstileToken?: string) =>
          parse<AnonToken>(
            await raw(
              "/api/v1/auth/anonymous",
              turnstileToken
                ? { method: "POST", body: JSON.stringify({ turnstile_token: turnstileToken }) }
                : { method: "POST" },
              null,
            ),
          );
        let issued: AnonToken;
        try {
          issued = await issue();
        } catch (e) {
          if (!(e instanceof ApiError) || e.code !== "HUMAN_CHECK_REQUIRED" || !e.siteKey) throw e;
          if (!humanCheck) throw e;
          // 사람 확인 응답 토큰은 한 번만 쓸 수 있어서, 실패하면 위젯을 새로 띄워 한 번 더 해 봅니다.
          let attempt = 0;
          let siteKey = e.siteKey;
          for (;;) {
            let checkToken: string;
            try {
              checkToken = await humanCheck(siteKey);
            } catch (checkError) {
              const message =
                checkError instanceof HumanCheckError ? checkError.message : "사람 확인을 하지 못했어요.";
              throw new ApiError(message, 403, null, null, "HUMAN_CHECK_FAILED");
            }
            try {
              issued = await issue(checkToken);
              break;
            } catch (again) {
              attempt += 1;
              if (
                attempt >= 2 ||
                !(again instanceof ApiError) ||
                again.code !== "HUMAN_CHECK_REQUIRED" ||
                !again.siteKey
              ) {
                throw again;
              }
              siteKey = again.siteKey;
            }
          }
        }
        writeToken(issued.token);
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
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

let browserClient: ApiClient | null = null;

/** 브라우저용 클라이언트 (토큰은 localStorage에 저장) */
export function getApi(): ApiClient {
  if (!browserClient) {
    const inBrowser = typeof window !== "undefined";
    browserClient = createApiClient({
      baseUrl: API_URL,
      storage: inBrowser ? window.localStorage : null,
      humanCheck: inBrowser ? createTurnstileCheck() : null,
    });
  }
  return browserClient;
}
