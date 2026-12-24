import type { Metadata } from "next";
import Link from "next/link";

import Pending from "@/components/Pending";
import SiteFooter from "@/components/SiteFooter";
import { DEFAULTS, PENDING, PRIVACY_EFFECTIVE_DATE, PRIVACY_OFFICER } from "@/lib/legal";
import { APP_NAME, APP_NAME_KO } from "@/lib/site";

export const metadata: Metadata = {
  title: `개인정보처리방침 · ${APP_NAME}`,
  alternates: { canonical: "/privacy" },
};

const ROWS: [string, string, string, React.ReactNode][] = [
  [
    "익명 ID (서비스가 만든 임의 문자열)",
    "처음 별을 띄우거나 공감할 때 기기(브라우저)마다 하나 발급",
    "공감·신고·조회를 한 사람당 한 번만 세기, 작성 횟수 제한",
    "별에 남은 기록과 같이 삭제 (아래 별 항목 참고)",
  ],
  [
    "별 본문(200자 이내)과 작성 시각",
    "별을 쓸 때",
    "서비스 제공",
    "살아 있는 별: 수명이 끝나면 즉시 삭제 / 영원히 남는 별: 운영자가 지우거나 서비스를 끝낼 때까지",
  ],
  [
    "공감·신고·조회 기록 (익명 ID, 종류, 시각)",
    "공감·신고하거나 별을 열어 볼 때",
    "중복 방지, 신고가 많은 별 가리기",
    "별 본문과 같음",
  ],
  [
    "이야기 본문(200자 이내), 작성 시각, 쓴 익명 ID, 이야기에 공감·신고한 기록",
    "별에 이야기를 이어 쓰거나 이야기에 공감·신고할 때",
    "서비스 제공, 중복 방지, 신고가 많은 이야기 가리기",
    "이어 쓴 별과 같음 (별이 사라지거나 지워지면 함께 삭제, 영원히 남는 별이 되면 함께 남음)",
  ],
  [
    "행성계 잇기 기록 (요청·연결 상태, 요청하거나 받아들인 익명 ID, 시각)",
    "행성계를 잇자고 요청하거나 받아들일 때",
    "행성계 사이의 선 보여 주기",
    "선이 끊기거나 둘 중 한 별이 사라지거나 지워지면 삭제",
  ],
  [
    "접속 IP를 서버 비밀 키로 바꾼 값(해시)",
    "익명 ID 발급, 별 작성·조회, 공감, 신고, 의견 보내기, 실시간 연결 때",
    "남용 방지(속도 제한, 같은 네트워크의 반응 수 제한)",
    "최대 7일 뒤 자동 삭제",
  ],
  [
    "의견 내용(종류, 본문, 보낸 화면의 경로, 시각)",
    "\"의견 보내기\"를 쓸 때",
    "오류 고치기, 서비스 개선",
    <>
      <Pending value={PENDING.feedbackRetention} label={`의견 보관 기간, 지금 설정 ${DEFAULTS.feedbackRetention}`} />
      {" "}뒤 자동 삭제. 누가 보냈는지(익명 ID, IP)는 저장하지 않음
    </>,
  ],
  [
    "하루 단위 사용 통계 (별·공감·신고·의견 수, 활동한 기기 수)",
    "서비스를 쓸 때",
    "서비스 운영 상태 확인",
    "약 13개월. 숫자만 남고 어떤 익명 ID가 활동했는지는 남지 않음",
  ],
  [
    "접속 기록: IP 주소, 접속 시각, 요청한 주소, 브라우저 정보",
    "모든 접속",
    "보안 사고 대응, 오류 확인",
    "서버 로그 용량(구성요소마다 약 50MB)을 넘으면 오래된 것부터 삭제",
  ],
];

export default function PrivacyPage() {
  return (
    <main className="legal">
      <Link href="/" className="back-link">
        ← 우주로
      </Link>
      <h1>개인정보처리방침</h1>
      <p className="muted">시행일: {PRIVACY_EFFECTIVE_DATE}</p>

      <p>
        {APP_NAME}({APP_NAME_KO}, 이하 &quot;서비스&quot;)는 가입 없이 쓰는 익명 SNS예요. 이름, 이메일, 전화번호 같은
        정보는 받지 않고, 서비스를 운영하는 데 꼭 필요한 정보만 아래처럼 처리합니다. 「개인정보 보호법」 제30조에 따라
        알립니다.
      </p>

      <h2>제1조 처리하는 정보와 목적, 보유 기간</h2>
      <div className="legal-table">
        <table>
          <thead>
            <tr>
              <th>정보</th>
              <th>언제 생기나요</th>
              <th>목적</th>
              <th>보유 기간</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map(([info, when, why, keep]) => (
              <tr key={info}>
                <td>{info}</td>
                <td>{when}</td>
                <td>{why}</td>
                <td>{keep}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        살아 있는 별은 처음 10분 동안 보이고, 조회와 공감을 받으면 수명이 늘어납니다(남은 수명은 최대 24시간). 점수가
        기준에 닿은 별은 &quot;영원히 남는 별&quot;이 되어 별자리에 남습니다. 베타 기간에는 초대 코드로 들어온 횟수만 세고,
        어떤 익명 ID가 어떤 코드를 썼는지는 남기지 않습니다.
      </p>

      <h2>제2조 처리하지 않는 정보</h2>
      <p>
        이름, 이메일, 전화번호, 생년월일, 위치, 주소록은 받지 않습니다. 글에 전화번호·이메일·주민등록번호 형태가 들어
        있으면 별을 띄우지 않고, 거절된 글은 저장하지 않습니다.
      </p>

      <h2>제3조 브라우저에 저장하는 것</h2>
      <ul>
        <li>쿠키, 광고·분석 도구는 쓰지 않습니다.</li>
        <li>
          익명 ID가 담긴 토큰을 브라우저 저장소(localStorage)에 둡니다. 브라우저 데이터를 지우면 새 익명 ID를 받게 되고,
          이전 익명 ID와는 이어지지 않습니다.
        </li>
        <li>초대 링크로 들어오면 익명 ID를 받을 때까지만 초대 코드를 브라우저 저장소에 둡니다.</li>
        <li>화면을 빨리 띄우려고 아이콘과 화면 파일을 브라우저에 저장합니다. 개인정보는 들어 있지 않습니다.</li>
      </ul>

      <h2>제4조 제3자 제공</h2>
      <p>이용자의 정보를 다른 곳에 제공하지 않습니다. 법령에 따라 수사기관 등이 요청하는 경우는 예외입니다.</p>

      <h2>제5조 처리 위탁과 국외 이전</h2>
      <div className="legal-table">
        <table>
          <thead>
            <tr>
              <th>받는 곳</th>
              <th>맡기는 일</th>
              <th>위치</th>
              <th>정보</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Amazon Web Services (Lightsail)</td>
              <td>서버와 저장소 운영</td>
              <td>대한민국(서울 리전)</td>
              <td>제1조의 정보 전부</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p>국외로 이전하는 정보는 없습니다.</p>

      <h2>제6조 파기</h2>
      <ul>
        <li>살아 있는 별과 그 기록은 수명이 끝나면 저장소에서 자동으로 지워집니다.</li>
        <li>IP 해시와 의견은 정해진 기간이 지나면, 접속 기록은 용량이 차면 오래된 것부터 자동으로 지워집니다.</li>
        <li>
          영원히 남는 별을 운영자가 지우면 본문과 반응 기록을 데이터베이스에서 지웁니다. 서버 백업 파일에서는{" "}
          <Pending value={PENDING.backupRetention} label={`백업 보관 기간, 지금 설정 ${DEFAULTS.backupRetention}`} /> 안에
          지워집니다.
        </li>
        <li>전자 파일은 되살릴 수 없는 방법으로 지웁니다.</li>
      </ul>

      <h2>제7조 이용자의 권리</h2>
      <p>
        이용자는 자기 정보의 열람, 정정, 삭제, 처리 정지를 요청할 수 있습니다. 가입이 없어서 별 ID나 공유 링크와 내용으로
        요청을 확인합니다. 개인정보가 담겼거나 권리를 침해하는 별은 아래 연락처로 알려 주시면 확인한 뒤 지웁니다. 작성자가
        직접 별을 지우는 기능은 아직 없습니다.
      </p>

      <h2>제8조 안전성 확보 조치</h2>
      <ul>
        <li>모든 접속은 HTTPS로 암호화합니다.</li>
        <li>IP는 서버 비밀 키로 바꾼 값으로만 저장하고, 원래 IP는 접속 기록에만 남습니다.</li>
        <li>익명 토큰과 관리자 세션은 서버 서명으로 위조를 막고, 관리자 로그인은 시도 횟수를 제한합니다.</li>
        <li>저장소는 외부에 열지 않고 비밀번호로 보호합니다. 비밀 값이 든 설정 파일은 운영자만 읽을 수 있습니다.</li>
        <li>
          관리자 기능은 운영자만 씁니다. <Pending value={PENDING.operatorCount} label="운영자 수" />
        </li>
      </ul>

      <h2>제9조 개인정보 보호책임자</h2>
      <ul>
        <li>이름: {PRIVACY_OFFICER.name}</li>
        <li>
          연락처(이메일): <a href={`mailto:${PRIVACY_OFFICER.email}`}>{PRIVACY_OFFICER.email}</a>
        </li>
      </ul>

      <h2>제10조 권익침해 구제 방법</h2>
      <ul>
        <li>개인정보분쟁조정위원회: 1833-6972, www.kopico.go.kr</li>
        <li>개인정보침해 신고센터: 118, privacy.kisa.or.kr</li>
        <li>대검찰청 사이버수사과: 1301, www.spo.go.kr</li>
        <li>경찰청 사이버수사국: 182, ecrm.cyber.go.kr</li>
      </ul>

      <h2>제11조 변경</h2>
      <p>이 방침은 {PRIVACY_EFFECTIVE_DATE}부터 적용합니다. 바뀌면 시행 7일 전부터 서비스 화면에 알립니다.</p>

      <SiteFooter />
    </main>
  );
}
