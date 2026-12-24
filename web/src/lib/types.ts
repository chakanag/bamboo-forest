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

/** 베타 설정 (GET /api/v1/auth/beta) */
export interface BetaInfo {
  invite_required: boolean;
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
