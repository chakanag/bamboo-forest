import type { Metadata } from "next";
import Link from "next/link";

import ConstellationSky from "@/components/ConstellationSky";
import { APP_NAME } from "@/lib/site";
import { fetchPermanent } from "@/lib/server";
import { excerpt } from "@/lib/stars";

export const dynamic = "force-dynamic";

const PER_PAGE = 60;

export const metadata: Metadata = {
  title: `별자리 · ${APP_NAME}`,
  description: "관심을 받아 영원히 남게 된 별들이 모인 곳이에요.",
  alternates: { canonical: "/constellation" },
};

interface Props {
  searchParams: Promise<{ page?: string }>;
}

function pageNumber(raw: string | undefined): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 && n <= 10_000 ? n : 1;
}

export default async function ConstellationPage({ searchParams }: Props) {
  const page = pageNumber((await searchParams).page);
  const data = await fetchPermanent(page, PER_PAGE);
  const stars = data?.posts.filter((s) => s.status === "permanent") ?? [];
  const pages = data ? Math.max(1, Math.ceil(data.total / PER_PAGE)) : 1;

  return (
    <main className="constellation">
      <header className="constellation-head">
        <div>
          <Link href="/" className="back-link">
            ← 우주로
          </Link>
          <h1>별자리</h1>
          <p className="muted">
            관심을 받아 영원히 남게 된 별들이에요.
            {data ? ` 지금까지 ${data.total.toLocaleString("ko-KR")}개.` : ""}
          </p>
        </div>
      </header>

      {!data && (
        <p className="constellation-empty muted" role="status">
          별자리를 불러오지 못했어요. 잠시 후 다시 열어 주세요.
        </p>
      )}

      {data && stars.length === 0 && (
        <p className="constellation-empty muted">
          아직 영원히 남은 별이 없어요. 우주에서 마음에 드는 별에 공감하면 그 별이 여기로 올라와요.
        </p>
      )}

      {stars.length > 0 && (
        <>
          <ConstellationSky stars={stars} />

          <ol className="constellation-list">
            {stars.map((s) => (
              <li key={s.id}>
                <Link href={`/star/${encodeURIComponent(s.id)}`}>
                  <span className="constellation-text">{excerpt(s.content, 120)}</span>
                  <span className="muted">
                    공감 {s.recommendations.toLocaleString("ko-KR")} · 본 사람{" "}
                    {s.views.toLocaleString("ko-KR")}
                  </span>
                </Link>
              </li>
            ))}
          </ol>

          {pages > 1 && (
            <nav className="constellation-pager" aria-label="별자리 쪽">
              {page > 1 ? (
                <Link href={page === 2 ? "/constellation" : `/constellation?page=${page - 1}`}>
                  이전
                </Link>
              ) : (
                <span aria-disabled="true">이전</span>
              )}
              <span className="muted">
                {page} / {pages}쪽
              </span>
              {page < pages ? (
                <Link href={`/constellation?page=${page + 1}`}>다음</Link>
              ) : (
                <span aria-disabled="true">다음</span>
              )}
            </nav>
          )}
        </>
      )}
    </main>
  );
}
