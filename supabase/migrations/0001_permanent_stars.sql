-- 영원히 남는 별 (1단계 코어 API)
--
-- API 서버(FastAPI)만 service role 키로 이 테이블을 읽고 씁니다.
-- RLS를 켜고 정책을 두지 않아, 클라이언트(anon 키)는 직접 접근할 수 없습니다.
-- 실행: Supabase 대시보드 SQL Editor에 붙여 넣거나 `supabase db push`.

create table if not exists public.stars (
    id              text primary key,
    content_type    text        not null default 'text' check (content_type in ('text')),
    content         text        not null,
    tags            jsonb       not null default '[]'::jsonb,
    author_id       text,                       -- 익명 ID (신원 정보 아님, 응답에 싣지 않음)
    created_at      timestamptz not null,
    promoted_at     timestamptz not null default now(),
    views           integer     not null default 0,
    recommendations integer     not null default 0,
    reports         integer     not null default 0,
    score           integer     not null default 0,
    status          text        not null default 'permanent'
                    check (status in ('permanent', 'blinded'))
);

create index if not exists stars_status_promoted_at_idx
    on public.stars (status, promoted_at desc, id desc);

-- 1인 1회 반응 기록 (조회·공감·신고)
create table if not exists public.star_reactions (
    star_id    text        not null references public.stars (id) on delete cascade,
    anon_id    text        not null,
    kind       text        not null check (kind in ('view', 'recommend', 'report')),
    created_at timestamptz not null default now(),
    primary key (star_id, anon_id, kind)
);

alter table public.stars enable row level security;
alter table public.star_reactions enable row level security;

-- 1인 1회 반응을 원자적으로 기록합니다.
-- 블라인드된 별에는 신고만 받습니다. 신고가 기준에 닿으면 블라인드합니다.
create or replace function public.react_to_star(
    p_star_id         text,
    p_anon_id         text,
    p_kind            text,
    p_blind_threshold integer
)
returns table (
    r_found           boolean,
    r_duplicate       boolean,
    r_views           integer,
    r_recommendations integer,
    r_reports         integer,
    r_score           integer,
    r_status          text,
    r_newly_blinded   boolean
)
language plpgsql
set search_path = public
as $$
declare
    v_star     public.stars%rowtype;
    v_inserted integer;
    v_blinded  boolean := false;
begin
    if p_kind not in ('view', 'recommend', 'report') then
        raise exception 'unknown reaction kind: %', p_kind;
    end if;

    select * into v_star from public.stars s where s.id = p_star_id for update;
    if not found then
        return query select false, false, 0, 0, 0, 0, null::text, false;
        return;
    end if;

    if v_star.status = 'blinded' and p_kind <> 'report' then
        return query select true, false, v_star.views, v_star.recommendations,
                            v_star.reports, v_star.score, v_star.status, false;
        return;
    end if;

    insert into public.star_reactions (star_id, anon_id, kind)
    values (p_star_id, p_anon_id, p_kind)
    on conflict do nothing;
    get diagnostics v_inserted = row_count;

    if v_inserted = 0 then
        return query select true, true, v_star.views, v_star.recommendations,
                            v_star.reports, v_star.score, v_star.status, false;
        return;
    end if;

    v_blinded := p_kind = 'report'
                 and v_star.status <> 'blinded'
                 and v_star.reports + 1 >= p_blind_threshold;

    update public.stars s set
        views           = s.views + (p_kind = 'view')::int,
        recommendations = s.recommendations + (p_kind = 'recommend')::int,
        reports         = s.reports + (p_kind = 'report')::int,
        status          = case when v_blinded then 'blinded' else s.status end
    where s.id = p_star_id
    returning * into v_star;

    return query select true, false, v_star.views, v_star.recommendations,
                        v_star.reports, v_star.score, v_star.status, v_blinded;
end;
$$;

-- 클라이언트 역할(anon, authenticated)이 함수를 직접 부르지 못하게 합니다 (API 서버만 사용).
revoke all on function public.react_to_star(text, text, text, integer) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        revoke all on function public.react_to_star(text, text, text, integer) from anon;
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        revoke all on function public.react_to_star(text, text, text, integer) from authenticated;
    end if;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
        grant execute on function public.react_to_star(text, text, text, integer) to service_role;
    end if;
end
$$;
