/**
 * 약관·개인정보처리방침에 들어가는 운영자 정보와 아직 정하지 않은 값
 *
 * 문구 원본은 운영자의 "SalStar 개인정보처리방침·이용약관 초안" 문서입니다.
 * 정하지 않은 값은 PENDING에 두고, 화면에는 노란 [정해 주세요] 표시로 보입니다.
 * 값을 정하면 여기만 고치면 두 페이지에 함께 반영됩니다.
 */

export const PRIVACY_OFFICER = {
  name: "김보성",
  email: "salstar.admin@gmail.com",
};

/** 개인정보처리방침 시행일 (초안에서 정함) */
export const PRIVACY_EFFECTIVE_DATE = "2026년 12월 24일";

/** null이면 아직 정하지 않은 값입니다. */
export const PENDING = {
  /** 접속 기록 보관 기간. null이면 "용량 기준(구성요소마다 약 50MB)" */
  accessLogRetention: null as string | null,
  /** 백업 파일 보관 기간 (서버 백업 스크립트 기본값은 14일) */
  backupRetention: null as string | null,
  /** 의견 보관 기간 (서버 기본값 FEEDBACK_RETENTION_DAYS=90) */
  feedbackRetention: null as string | null,
  /** 권리 침해 신고 처리 기한 */
  takedownDeadline: null as string | null,
  /** 서비스 종료 알림 기간 (초안: 30일) */
  shutdownNotice: null as string | null,
  /** 관리자 기능을 쓰는 운영자 수 */
  operatorCount: null as string | null,
  /** 작성자가 직접 별을 지우는 기능을 만들지 */
  selfDelete: null as string | null,
  /** 이용약관 시행일 */
  termsEffectiveDate: null as string | null,
};

export const DEFAULTS = {
  backupRetention: "14일",
  feedbackRetention: "90일",
  shutdownNotice: "30일",
};
