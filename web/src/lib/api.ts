/**
 * SalStar(살별) API 클라이언트
 *
 * - 읽기(목록·상세)는 토큰 없이 됩니다. 토큰이 있으면 상세 조회가 1인 1회 조회로 셉니다.
 * - 쓰기·공감·신고는 익명 토큰이 필요해서, 없으면 먼저 받아 기기에 저장합니다.
 * - 저장된 토큰이 서버에서 거절되면(서버 키가 바뀐 경우 등) 버리고 새로 받아 한 번 다시 시도합니다.
 * - 서버가 토큰을 줄 때 사람 확인을 요구하면(403 HUMAN_CHECK_REQUIRED) 사람 확인을 거쳐 다시 요청합니다.
 * - 가입한 사람은 익명 토큰 대신 계정 세션 토큰을 보냅니다. 세션이 끝났으면 몰래 새 익명 ID로 바꾸지 않고
 *   SESSION_EXPIRED로 알려 줍니다(내 별로 알고 쓴 글이 남의 것이 되지 않게).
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
  AccountInfo,
  AnonToken,
  BetaInfo,
  Cosmos,
  CreatedReply,
  CreatedStar,
  LinkList,
  LinkResult,
  LinkSuggestion,
  MyStars,
  PasskeyCeremony,
  ReplyList,
  ReplyReactResult,
  FeedbackKind,
  RejectReason,
  RecommendResult,
  ReportResult,
  SessionIssued,
  SignupResult,
  Star,
  StarList,
} from "./types";

export const TOKEN_STORAGE_KEY = "bamboo-forest.anon-token";
export const SESSION_STORAGE_KEY = "salstar.session";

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
  /** 로그인하거나 로그아웃하면 불립니다 */
  onSessionChange?: () => void;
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
  onSessionChange,
}: ApiClientOptions) {
  const root = baseUrl.replace(/\/+$/, "");
  const doFetch: typeof fetch = fetchImpl ?? ((...args) => globalThis.fetch(...args));
  const memory = new Map<string, string>();
  let pending: Promise<string> | null = null;

  function read(key: string): string | null {
    try {
      return storage?.getItem(key) ?? memory.get(key) ?? null;
    } catch {
      return memory.get(key) ?? null;
    }
  }

  function write(key: string, value: string | null) {
    if (value) memory.set(key, value);
    else memory.delete(key);
    try {
      if (value) storage?.setItem(key, value);
      else storage?.removeItem(key);
    } catch {
      // 사생활 보호 모드 등으로 저장이 안 되면 메모리에만 둡니다.
    }
  }

  const readSession = () => read(SESSION_STORAGE_KEY);
  const readToken = () => read(TOKEN_STORAGE_KEY);
  const writeToken = (token: string | null) => write(TOKEN_STORAGE_KEY, token);

  function writeSession(token: string | null) {
    write(SESSION_STORAGE_KEY, token);
    onSessionChange?.();
  }

  /** 로그인 결과를 저장합니다. 이 기기의 익명 ID가 계정에 이어졌으면 옛 익명 토큰은 버립니다. */
  function signedIn<T extends SessionIssued>(result: T): T {
    if (result.linked_device) writeToken(null);
    writeSession(result.token);
    return result;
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

  /**
   * 요청에 쓸 토큰: 로그인했으면 계정 세션, 아니면 익명 토큰. 둘 다 없으면 익명 토큰을 새로 받습니다.
   * 동시에 여러 번 불려도 한 번만 받습니다.
   */
  async function ensureToken(): Promise<string> {
    const existing = readSession() ?? readToken();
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
    else if (auth === "optional") token = readSession() ?? readToken();

    let res = await raw(path, init, token);
    if (res.status === 401 && token && token === readSession()) {
      // 로그인이 풀림(다른 기기에서 로그아웃시켰거나 오래 안 씀). 쓰기는 멈추고 알려 줍니다.
      writeSession(null);
      if (auth !== "required") res = await raw(path, init, null);
    } else if (res.status === 401 && token) {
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

  /** 이 기기의 익명 토큰으로 부르는 가입·로그인 요청. 로그인은 토큰이 없어도 됩니다. */
  async function withDevice<T>(path: string, body: unknown, token = readToken()): Promise<T> {
    return parse<T>(await raw(path, { method: "POST", body: JSON.stringify(body ?? {}) }, token));
  }

  /** 가입은 익명 토큰이 꼭 필요합니다. 맞지 않는 토큰이면 새로 받아 한 번 다시 시도합니다. */
  async function withFreshDevice<T>(path: string): Promise<T> {
    const token = await ensureToken();
    try {
      return await withDevice<T>(path, null, token);
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 401) throw e;
      writeToken(null);
      return withDevice<T>(path, null, await ensureToken());
    }
  }

  const post = (body?: unknown): RequestInit =>
    body === undefined ? { method: "POST" } : { method: "POST", body: JSON.stringify(body) };
  /** 계정 관리 요청 (로그인한 상태에서만) */
  const asMember = <T>(path: string, init: RequestInit = {}) =>
    request<T>(`/api/v1/account${path}`, init, "required");

  const id = (postId: string) => encodeURIComponent(postId);

  return {
    ensureToken,
    hasToken: () => (readSession() ?? readToken()) !== null,
    /** 이 기기에 아직 계정에 잇지 않은 익명 ID가 있는지 */
    hasDeviceToken: () => readToken() !== null,
    isSignedIn: () => readSession() !== null,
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
    /** 내가 띄운 별과 쓴 이야기. 이 기기에서 쓴 적이 없으면 서버에 묻지 않고 빈 목록입니다. */
    myStars: async (): Promise<MyStars> =>
      (readSession() ?? readToken())
        ? request<MyStars>("/api/v1/me/stars", {}, "required")
        : { stars: [], stories: [], has_account: false },

    // 가입 ----------------------------------------------------------------
    startPasskeySignup: () => withFreshDevice<PasskeyCeremony>("/api/v1/account/passkey/signup/options"),
    finishPasskeySignup: async (ceremonyId: string, credential: unknown) =>
      signedIn(
        await withDevice<SignupResult>("/api/v1/account/passkey/signup", {
          ceremony_id: ceremonyId,
          credential,
        }),
      ),
    startCodeSignup: () =>
      withFreshDevice<{ recovery_code: string }>("/api/v1/account/code/signup/start"),
    finishCodeSignup: async (code: string) =>
      signedIn(await withDevice<SignupResult>("/api/v1/account/code/signup", { recovery_code: code })),

    // 로그인 --------------------------------------------------------------
    startPasskeyLogin: () =>
      withDevice<PasskeyCeremony>("/api/v1/account/passkey/login/options", null, null),
    finishPasskeyLogin: async (ceremonyId: string, credential: unknown, linkDevice: boolean) =>
      signedIn(
        await withDevice<SessionIssued>("/api/v1/account/passkey/login", {
          ceremony_id: ceremonyId,
          credential,
          link_device: linkDevice,
        }),
      ),
    codeLogin: async (code: string, linkDevice: boolean) =>
      signedIn(
        await withDevice<SessionIssued>("/api/v1/account/code/login", {
          recovery_code: code,
          link_device: linkDevice,
        }),
      ),

    // 계정 관리 -----------------------------------------------------------
    account: () => asMember<AccountInfo>(""),
    startReauth: () => asMember<PasskeyCeremony>("/reauth/passkey/options", post()),
    finishReauth: (ceremonyId: string, credential: unknown) =>
      asMember<null>("/reauth/passkey", post({ ceremony_id: ceremonyId, credential })),
    codeReauth: (code: string) => asMember<null>("/reauth/code", post({ recovery_code: code })),
    startAddPasskey: () => asMember<PasskeyCeremony>("/passkeys/options", post()),
    finishAddPasskey: (ceremonyId: string, credential: unknown) =>
      asMember<null>("/passkeys", post({ ceremony_id: ceremonyId, credential })),
    deletePasskey: (passkeyId: number) => asMember<null>(`/passkeys/${passkeyId}`, { method: "DELETE" }),
    renewRecoveryCode: () => asMember<{ recovery_code: string }>("/recovery-code", post()),
    logoutOthers: () => asMember<{ logged_out: number }>("/logout-others", post()),
    /** 이 기기에서 로그아웃. 서버에 닿지 못하면 로그인 상태를 그대로 두고 오류를 냅니다. */
    logout: async () => {
      try {
        await asMember<null>("/logout", post());
      } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 401) throw e;
      }
      writeSession(null);
    },
    /** 탈퇴. stars: 별도 지울지(delete), 작성자 기록만 지우고 남길지(keep) */
    deleteAccount: async (stars: "delete" | "keep") => {
      await asMember<null>(`?stars=${stars}`, { method: "DELETE" });
      writeSession(null);
    },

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

/** 로그인·로그아웃하면 window에 나는 이벤트 */
export const SESSION_EVENT = "salstar:session";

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
      onSessionChange: inBrowser ? () => window.dispatchEvent(new Event(SESSION_EVENT)) : undefined,
    });
  }
  return browserClient;
}
