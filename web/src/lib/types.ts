/** FastAPI 응답 모양 (app/schemas/post.py와 맞춥니다) */

export type StarStatus = "active" | "blinded" | "expired" | "permanent";

export interface Star {
  id: string;
  content_type: "text";
  content: string;
  created_at: string;
  ttl_seconds: number;
  expires_at: string | null;
  tags: string[];
  views: number;
  recommendations: number;
  reports: number;
  score: number;
  brightness: number;
  status: StarStatus;
  /** 이 별에 이어 쓴 이야기(행성) 수. 기준 수 이상이면 행성계 */
  planets: number;
}

/** 자해·자살 관련 글에 서버가 함께 보내는 도움 안내 */
export interface SupportNotice {
  message: string;
  phone: string;
}

/** 별 생성 응답: 별 정보 + 필요할 때 도움 안내 */
export interface CreatedStar extends Star {
  support: SupportNotice | null;
}

/** 모더레이션 거절 사유 (400, 503 응답의 detail.reason) */
export type RejectReason = "personal_info" | "blocked_word" | "unsafe" | "moderation_unavailable";

export interface StarList {
  posts: Star[];
  total: number;
  page: number;
  per_page: number;
}

export interface RecommendResult {
  success: boolean;
  already_recommended: boolean;
  recommendations: number;
  ttl_seconds: number;
  score: number;
  brightness: number;
  is_permanent: boolean;
  promoted: boolean;
  message: string | null;
}

export interface ReportResult {
  success: boolean;
  already_reported: boolean;
  reports: number;
  message: string | null;
}

export interface AnonToken {
  token: string;
  token_type: "bearer";
}

/** 화면에서 쓰는 별: 받은 시각을 같이 들고 다니며 남은 수명을 계산합니다. */
export interface LiveStar extends Star {
  /** 이 별 정보를 받은 시각 (ms) */
  fetchedAt: number;
}

/** 처음 열릴 때 보는 설정 (GET /api/v1/auth/beta) */
export interface BetaInfo {
  invite_required: boolean;
  /** 선택 가입을 받고 있는지 */
  signup_open: boolean;
  /** 아직 안 열었으면 가입을 여는 날 (YYYY-MM-DD) */
  signup_opens_on: string | null;
}

/** 의견 종류: 버그, 제안, 기타 */
export type FeedbackKind = "bug" | "idea" | "other";

/** 이야기(행성): 별 하나에 이어 쓴 짧은 글. 부모 별과 함께 살고 함께 사라집니다. */
export type ReplyStatus = "active" | "blinded" | "permanent";

export interface Reply {
  id: string;
  star_id: string;
  content: string;
  created_at: string;
  recommendations: number;
  reports: number;
  status: ReplyStatus;
}

export interface ReplyList {
  star_id: string;
  replies: Reply[];
  total: number;
  is_system: boolean;
  system_min_planets: number;
}

export interface StarAfterReply {
  id: string;
  planets: number;
  is_system: boolean;
  ttl_seconds: number;
  expires_at: string | null;
  score: number;
  brightness: number;
  status: "active" | "permanent";
}

export interface CreatedReply {
  reply: Reply;
  star: StarAfterReply;
  became_system: boolean;
  support: SupportNotice | null;
}

export interface ReplyReactResult {
  success: boolean;
  duplicate: boolean;
  recommendations: number;
  reports: number;
  status: ReplyStatus;
  message: string | null;
}

/** 잇기 요청·수락 결과: linked면 선이 이어졌고, requested면 상대 별지기를 기다립니다. */
export interface LinkResult {
  state: "linked" | "requested";
  newly_linked: boolean;
  message: string | null;
}

/** 이 행성계에서 본 다른 행성계와의 선이나 요청 */
export interface LinkItem {
  star: Star;
  state: "linked" | "outgoing" | "incoming";
}

/** 행성계 하나의 선. 요청은 별지기에게만 보입니다. */
export interface LinkList {
  star_id: string;
  is_keeper: boolean;
  links: LinkItem[];
}

export interface LinkSuggestion {
  star: Star;
  similarity: number;
}

/** 서로 허락해 이어진 두 행성계 (a < b) */
export interface CosmosLink {
  a: string;
  b: string;
}

/** 선으로 이어진 행성계 묶음 */
export interface Galaxy {
  id: string;
  star_ids: string[];
}

/** 우주 지도 (GET /api/v1/cosmos) */
export interface Cosmos {
  links: CosmosLink[];
  galaxies: Galaxy[];
  system_min_planets: number;
  galaxy_min_systems: number;
}

/** 패스키를 만들거나 쓸 때 서버가 주는 설정 (바이트 값은 base64url) */
export interface PasskeyOptionsJson {
  challenge: string;
  [key: string]: unknown;
}

export interface PasskeyCeremony {
  ceremony_id: string;
  public_key: PasskeyOptionsJson;
}

/** 로그인 결과 */
export interface SessionIssued {
  token: string;
  /** 이 기기의 익명 ID(와 별)가 이번에 계정에 이어졌는지 */
  linked_device: boolean;
}

export interface SignupResult extends SessionIssued {
  /** 지금 한 번만 보여 주는 복구 코드 */
  recovery_code: string;
}

export interface PasskeyInfo {
  id: number;
  created_at: string;
  last_used_at: string | null;
  synced: boolean;
}

export interface AccountInfo {
  created_at: string;
  recovery_created_at: string;
  passkeys: PasskeyInfo[];
  sessions: number;
}

/** 내가 띄운 별과 쓴 이야기 (나에게만 보임) */
export interface MyStars {
  stars: Star[];
  stories: { reply: Reply; star: Star }[];
  has_account: boolean;
}
