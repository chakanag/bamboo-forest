import { NEXT_POLICY_CHANGE, POLICY_CHANGE } from "@/lib/legal";

/** 두 문서 맨 위에 두는 설명: 무엇이 바뀌었는지 */
export default function PolicyChange({ children }: { children: React.ReactNode }) {
  return (
    <div className="legal-draft">
      <strong>{POLICY_CHANGE.date}에 바뀐 내용</strong>
      <br />
      {children} 이전 시행일은 {POLICY_CHANGE.previousDate}입니다.
      <br />
      처음에는 {POLICY_CHANGE.announcedDate}부터 적용한다고 알렸지만, 가입을 먼저 열면서 앞당겼습니다. 그래서 이번에는 시행
      7일 전부터 알린다는 약속을 다 지키지 못했습니다.
    </div>
  );
}

/** 두 문서 맨 위에 두는 설명: 곧 무엇이 바뀌는지 */
export function NextPolicyChange({ children }: { children: React.ReactNode }) {
  return (
    <div className="legal-draft">
      <strong>{NEXT_POLICY_CHANGE.date}에 바뀌는 내용</strong>
      <br />
      {children} 그 전날까지는 지금 내용이 그대로 적용됩니다.
    </div>
  );
}
