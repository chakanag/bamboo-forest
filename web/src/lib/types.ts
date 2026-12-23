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
