/**
 * 약관·개인정보처리방침에 들어가는 운영자 정보와 아직 정하지 않은 값
 *
 * 문구 원본은 운영자의 "SalStar 개인정보처리방침·이용약관 초안" 문서입니다.
 * 정하지 않은 값은 PENDING에 두고, 화면에는 노란 [정해 주세요] 표시로 보입니다.
 * 값을 정하면 여기만 고치면 두 페이지에 함께 반영됩니다.
 */

export const PRIVACY_OFFICER = {
  name: "SalStar 개인정보 담당",
  email: "salstar.admin@gmail.com",
};

/** 개인정보처리방침 시행일 (초안에서 정함) */
export const PRIVACY_EFFECTIVE_DATE = "2026년 12월 24일";

/**
 * 운영자가 정한 값 (2026-12-24 Kim이 제안값으로 정함). null로 두면 그 자리에 노란 [정해 주세요] 표시가 보입니다.
 * 접속 기록은 용량 기준(구성요소마다 약 50MB)으로 두기로 해서 따로 값을 두지 않습니다.
 * 작성자가 직접 지우는 기능은 "아직 없음" 문장만 둡니다.
 */
export const PENDING = {
  /** 백업 파일 보관 기간 (서버 BACKUP_KEEP_DAYS와 맞춤) */
  backupRetention: "14일" as string | null,
  /** 의견 보관 기간 (서버 FEEDBACK_RETENTION_DAYS와 맞춤) */
  feedbackRetention: "90일" as string | null,
  /** 권리 침해 신고 처리 기한 */
  takedownDeadline: "운영자는 신고를 받은 날부터 7일 안에 처리합니다." as string | null,
  /** 서비스 종료 알림 기간 */
  shutdownNotice: "30일" as string | null,
  /** 관리자 기능을 쓰는 운영자 수 */
  operatorCount: "운영자는 1명입니다." as string | null,
  /** 이용약관 시행일 */
  termsEffectiveDate: "2026년 12월 24일" as string | null,
};

export const DEFAULTS = {
  backupRetention: "14일",
  feedbackRetention: "90일",
  shutdownNotice: "30일",
};
