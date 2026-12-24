-- 이야기(행성): 영원히 남는 별에 이어 쓴 이야기
--
-- 살아 있는 별의 이야기는 Redis에 있고 별과 함께 사라집니다. 별이 영원히 남게 되면
-- 이야기도 여기로 옮겨지고, 그 뒤로 쓰는 이야기는 바로 여기에 저장됩니다.
-- API 서버만 service role 키로 읽고 씁니다 (RLS를 켜고 정책을 두지 않음).
-- 실행: Supabase 대시보드 SQL Editor에 붙여 넣거나 `supabase db push`.

alter table public.stars add column if not exists planets integer not null default 0;

create table if not exists public.star_replies (
    id              text primary key,
    star_id         text        not null references public.stars (id) on delete cascade,
    content         text        not null,
    author_id       text,                       -- 익명 ID (응답에 싣지 않음)
    created_at      timestamptz not null,
    recommendations integer     not null default 0,
    reports         integer     not null default 0,
    status          text        not null default 'permanent'
                    check (status in ('permanent', 'blinded'))
);

create index if not exists star_replies_star_idx
    on public.star_replies (star_id, created_at, id);

create table if not exists public.star_reply_reactions (
    reply_id   text        not null references public.star_replies (id) on delete cascade,
    anon_id    text        not null,
    kind       text        not null check (kind in ('recommend', 'report')),
    created_at timestamptz not null default now(),
    primary key (reply_id, anon_id, kind)
);

alter table public.star_replies enable row level security;
alter table public.star_reply_reactions enable row level security;

-- 별의 이야기 수(planets)를 실제 행 수로 맞춥니다.
create or replace function public.refresh_star_planets(p_star_id text)
returns integer
language plpgsql
set search_path = public
as $$
declare
    v_count integer;
begin
    select count(*) into v_count from public.star_replies r where r.star_id = p_star_id;
    update public.stars s set planets = v_count where s.id = p_star_id;
    return v_count;
end;
$$;

-- 영원히 남는 별에 이야기를 원자적으로 더합니다. 가려진 별에는 더하지 않습니다.
create or replace function public.add_star_reply(
    p_id         text,
    p_star_id    text,
    p_content    text,
    p_author_id  text,
    p_created_at timestamptz,
    p_max        integer
)
returns table (r_found boolean, r_full boolean, r_planets integer)
language plpgsql
set search_path = public
as $$
declare
    v_star public.stars%rowtype;
begin
    select * into v_star from public.stars s where s.id = p_star_id for update;
    if not found or v_star.status <> 'permanent' then
        return query select false, false, 0;
        return;
    end if;
    if v_star.planets >= p_max then
        return query select true, true, v_star.planets;
        return;
    end if;
    insert into public.star_replies (id, star_id, content, author_id, created_at)
    values (p_id, p_star_id, p_content, p_author_id, p_created_at);
    update public.stars s set planets = s.planets + 1
    where s.id = p_star_id
    returning * into v_star;
    return query select true, false, v_star.planets;
end;
$$;

-- 이야기에 1인 1회 공감·신고. 가려진 이야기에는 신고만 받습니다.
create or replace function public.react_to_star_reply(
    p_star_id         text,
    p_reply_id        text,
    p_anon_id         text,
    p_kind            text,
    p_blind_threshold integer
)
returns table (
    r_found           boolean,
    r_duplicate       boolean,
    r_recommendations integer,
    r_reports         integer,
    r_status          text,
    r_newly_blinded   boolean
)
language plpgsql
set search_path = public
as $$
declare
    v_reply    public.star_replies%rowtype;
    v_inserted integer;
    v_blinded  boolean := false;
begin
    if p_kind not in ('recommend', 'report') then
        raise exception 'unknown reaction kind: %', p_kind;
    end if;

    select * into v_reply from public.star_replies r
    where r.id = p_reply_id and r.star_id = p_star_id
    for update;
    if not found then
        return query select false, false, 0, 0, null::text, false;
        return;
    end if;

    if v_reply.status = 'blinded' and p_kind <> 'report' then
        return query select true, false, v_reply.recommendations, v_reply.reports,
                            v_reply.status, false;
        return;
    end if;

    insert into public.star_reply_reactions (reply_id, anon_id, kind)
    values (p_reply_id, p_anon_id, p_kind)
    on conflict do nothing;
    get diagnostics v_inserted = row_count;
    if v_inserted = 0 then
        return query select true, true, v_reply.recommendations, v_reply.reports,
                            v_reply.status, false;
        return;
    end if;

    v_blinded := p_kind = 'report'
                 and v_reply.status <> 'blinded'
                 and v_reply.reports + 1 >= p_blind_threshold;

    update public.star_replies r set
        recommendations = r.recommendations + (p_kind = 'recommend')::int,
        reports         = r.reports + (p_kind = 'report')::int,
        status          = case when v_blinded then 'blinded' else r.status end
    where r.id = p_reply_id
    returning * into v_reply;

    return query select true, false, v_reply.recommendations, v_reply.reports,
                        v_reply.status, v_blinded;
end;
$$;

-- 클라이언트 역할(anon, authenticated)이 함수를 직접 부르지 못하게 합니다 (API 서버만 사용).
do $$
declare
    f text;
begin
    foreach f in array array[
        'public.refresh_star_planets(text)',
        'public.add_star_reply(text, text, text, text, timestamptz, integer)',
        'public.react_to_star_reply(text, text, text, text, integer)'
    ] loop
        execute format('revoke all on function %s from public', f);
        if exists (select 1 from pg_roles where rolname = 'anon') then
            execute format('revoke all on function %s from anon', f);
        end if;
        if exists (select 1 from pg_roles where rolname = 'authenticated') then
            execute format('revoke all on function %s from authenticated', f);
        end if;
        if exists (select 1 from pg_roles where rolname = 'service_role') then
            execute format('grant execute on function %s to service_role', f);
        end if;
    end loop;
end
$$;
