-- 내 별 보기와 탈퇴: 작성자(익명 ID)로 별과 이야기를 찾습니다.
-- 계정 자체는 여기 두지 않습니다 (API 서버의 SQLite, app/services/account_store.py).
-- 실행: Supabase 대시보드 SQL Editor에 붙여 넣거나 `supabase db push`.

create index if not exists stars_author_idx on public.stars (author_id);
create index if not exists star_replies_author_idx on public.star_replies (author_id);
create index if not exists star_reactions_anon_idx on public.star_reactions (anon_id);
create index if not exists star_reply_reactions_anon_idx on public.star_reply_reactions (anon_id);
