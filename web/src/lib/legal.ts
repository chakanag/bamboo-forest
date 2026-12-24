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

/**
 * 개인정보처리방침·이용약관을 바꿀 때 알리는 내용. 두 문서 모두 "시행 7일 전부터 화면에 알린다"고
 * 약속했으므로, 시행일은 이 내용이 서비스에 올라간 날부터 7일 뒤여야 합니다.
 * 서버의 ACCOUNTS_OPEN_ON(가입을 여는 날)도 이 날짜와 맞춥니다.
 */
export const POLICY_CHANGE = {
  /** 시행 시각 (한국 시간) */
  startsAt: "2027-01-01T00:00:00+09:00",
  date: "2027년 1월 1일",
  previousDate: "2026년 12월 24일",
  summary: "다른 기기에서도 내 별을 이어 볼 수 있는 선택 가입이 생겨요.",
};

/** 개인정보처리방침 시행일 */
export const PRIVACY_EFFECTIVE_DATE = POLICY_CHANGE.date;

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
  termsEffectiveDate: POLICY_CHANGE.date as string | null,
};

export const DEFAULTS = {
  backupRetention: "14일",
  feedbackRetention: "90일",
  shutdownNotice: "30일",
};
