import { POLICY_CHANGE } from "@/lib/legal";

/** 두 문서 맨 위에 두는 설명: 무엇이 바뀌는지 */
export default function PolicyChange({ children }: { children: React.ReactNode }) {
  return (
    <div className="legal-draft">
      <strong>{POLICY_CHANGE.date}에 바뀌는 내용</strong>
      <br />
      {children} 그 전날까지는 가입과 계정에 관한 내용을 뺀 나머지가 지금처럼 적용됩니다. 이전 시행일은{" "}
      {POLICY_CHANGE.previousDate}입니다.
    </div>
  );
}
