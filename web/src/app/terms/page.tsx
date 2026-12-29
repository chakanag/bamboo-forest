import type { Metadata } from "next";
import Link from "next/link";

import Pending from "@/components/Pending";
import PolicyChange, { NextPolicyChange } from "@/components/PolicyChange";
import SiteFooter from "@/components/SiteFooter";
import { DEFAULTS, PENDING } from "@/lib/legal";
import { APP_NAME, APP_NAME_KO } from "@/lib/site";

export const metadata: Metadata = {
  title: `이용약관 · ${APP_NAME}`,
  alternates: { canonical: "/terms" },
};

export default function TermsPage() {
  return (
    <main className="legal">
      <Link href="/" className="back-link">
        ← 우주로
      </Link>
      <h1>이용약관</h1>
      <p className="muted">
        시행일: <Pending value={PENDING.termsEffectiveDate} label="시행일" />
      </p>

      <NextPolicyChange>
        제6조(별 관리)에 한 항목을 더합니다. &quot;운영자는 제5조를 어긴 글을 쓴 사람이 30일까지 정한 기간 동안 새 별과
        이야기를 쓰지 못하게 할 수 있습니다. 이때 언제까지인지 화면에 알립니다.&quot;
      </NextPolicyChange>

      <PolicyChange>
        선택 가입이 생겼습니다. 제2조(계정), 제3조(가입, 복구 코드, 탈퇴), 제4조(탈퇴할 때 별), 제5조(다른 사람의 계정)가
        바뀌었습니다. 가입하지 않고 쓰는 방법은 그대로입니다. 베타 기간에 초대 코드가 있어야 별을 띄울 수 있다는 조건(제3조,
        제5조)도 없앴는데, 이 내용은 미리 알리지 못하고 함께 바꿨습니다.
      </PolicyChange>

      <h2>제1조 목적</h2>
      <p>
        이 약관은 {APP_NAME}({APP_NAME_KO}, 이하 &quot;서비스&quot;)를 쓰는 조건과 운영자·이용자의 권리와 책임을
        정합니다.
      </p>

      <h2>제2조 용어</h2>
      <ul>
        <li>
          <strong>별</strong>: 이용자가 올리는 200자 이내의 글.
        </li>
        <li>
          <strong>살아 있는 별</strong>: 수명이 있는 별. 처음 10분 동안 보이고, 조회와 공감을 받으면 수명이 늘며, 수명이
          끝나면 사라집니다.
        </li>
        <li>
          <strong>영원히 남는 별</strong>: 점수가 기준에 닿아 별자리에 계속 남는 별.
        </li>
        <li>
          <strong>익명 ID</strong>: 가입 없이 기기마다 하나씩 발급하는 임의 식별값.
        </li>
        <li>
          <strong>계정</strong>: 여러 기기의 익명 ID를 하나로 잇는 것. 이름이나 이메일 없이 패스키와 복구 코드로 만듭니다.
        </li>
      </ul>

      <h2>제3조 이용</h2>
      <ol>
        <li>가입 없이 쓸 수 있고, 처음 별을 띄우거나 공감할 때 익명 ID를 받습니다.</li>
        <li>
          초대 코드 없이 누구나 별을 띄우고 공감·신고·의견 보내기를 할 수 있습니다.
        </li>
        <li>서비스는 무료입니다.</li>
        <li>
          가입은 선택입니다. 가입하지 않아도 모든 기능을 쓸 수 있고, 가입하면 다른 기기에서도 내 별을 이어 볼 수 있습니다.
        </li>
        <li>
          복구 코드는 이용자가 직접 보관합니다. 서비스는 이용자를 확인할 연락처를 받지 않으므로,{" "}
          <strong>패스키와 복구 코드를 모두 잃으면 운영자도 계정을 되찾아 줄 수 없습니다.</strong>
        </li>
        <li>
          가입한 이용자는 언제든지 <Link href="/me">내 별</Link>에서 탈퇴할 수 있습니다.
        </li>
      </ol>

      <h2>제4조 별과 권리</h2>
      <ol>
        <li>
          별의 권리는 쓴 사람에게 있습니다. 이용자는 서비스가 별을 화면에 보여 주고, 공유 링크와 미리보기 이미지로
          퍼뜨리는 것을 허락합니다.
        </li>
        <li>
          살아 있는 별은 수명이 끝나면 지워지고 되살릴 수 없습니다. 영원히 남는 별은 운영자가 지우기 전까지 남습니다.
        </li>
        <li>
          탈퇴할 때는 띄운 별과 쓴 이야기를 모두 지우거나, 글은 남기고 작성자 기록만 지울 수 있습니다. 별을 지우면 그 별에
          다른 사람이 이어 쓴 이야기도 함께 사라집니다. 둘 다 되돌릴 수 없습니다.
        </li>
        <li>
          별을 하나씩 골라 직접 지우는 기능은 아직 없습니다. 지워야 할 별은{" "}
          <Link href="/privacy">개인정보처리방침</Link>의 연락처로 알려 주세요.
        </li>
      </ol>

      <h2>제5조 금지 행위</h2>
      <ul>
        <li>다른 사람의 개인정보(이름과 연락처, 주소, 사진 등)를 올리는 일</li>
        <li>명예를 훼손하거나 모욕·괴롭힘·혐오를 담은 글</li>
        <li>음란물, 불법 정보, 다른 사람의 저작권을 침해하는 글</li>
        <li>익명 ID를 여러 개 받거나 자동화 도구를 써서 공감·신고·조회를 조작하는 일</li>
        <li>다른 사람의 복구 코드나 로그인 상태를 써서 그 사람의 계정에 들어가는 일</li>
        <li>서비스를 공격하거나 정상 운영을 방해하는 일</li>
      </ul>

      <h2>제6조 별 관리</h2>
      <ol>
        <li>전화번호·이메일·주민등록번호 형태나 금칙어가 들어간 글은 띄우지 않습니다.</li>
        <li>신고가 정해진 수에 닿은 별은 자동으로 가려집니다(블라인드).</li>
        <li>
          운영자는 제5조를 어긴 별, 권리 침해 신고를 받은 별, 법령상 지워야 하는 별을 신고 수와 관계없이 가리거나 지울 수
          있습니다.
        </li>
        <li>
          자기 권리를 침해당했다는 신고는 별 링크와 사유를 적어 연락처로 보내 주세요. 운영자는 확인하는 동안 별을 먼저
          가릴 수 있습니다. <Pending value={PENDING.takedownDeadline} label="처리 기한" />
        </li>
        <li>자해·자살과 관련된 글을 쓰면 상담 전화(109) 안내를 함께 보여 줍니다.</li>
      </ol>

      <h2>제7조 서비스 변경과 중단</h2>
      <p>
        운영자는 서비스의 기능을 바꾸거나 멈출 수 있습니다. 서비스를 끝낼 때는{" "}
        <Pending value={PENDING.shutdownNotice} label={`알림 기간, 초안 ${DEFAULTS.shutdownNotice}`} /> 전에 화면에
        알리고, 남은 정보는 개인정보처리방침에 따라 지웁니다.
      </p>

      <h2>제8조 책임</h2>
      <ol>
        <li>별의 내용에 대한 책임은 쓴 사람에게 있습니다.</li>
        <li>
          운영자는 무료 서비스의 특성상 고의나 중대한 과실이 없는 한, 별이 사라지거나 서비스가 멈춰서 생긴 손해를 책임지지
          않습니다.
        </li>
      </ol>

      <h2>제9조 분쟁</h2>
      <p>이 약관은 대한민국 법을 따릅니다. 분쟁은 민사소송법에 따른 관할 법원에서 다룹니다.</p>

      <h2>부칙</h2>
      <p>
        이 약관은 <Pending value={PENDING.termsEffectiveDate} label="시행일" />
        부터 적용합니다. 바꿀 때는 시행 7일 전부터 화면에 알립니다.
      </p>

      <SiteFooter />
    </main>
  );
}
