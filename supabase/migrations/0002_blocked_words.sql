-- 금칙어와 변경 이력 (관리자 기능)
--
-- API 서버(FastAPI)만 service role 키로 이 테이블을 읽고 씁니다.
-- RLS를 켜고 정책을 두지 않아, 클라이언트(anon 키)는 직접 접근할 수 없습니다.
-- 쓰기는 아래 함수로만 해서 금칙어 변경과 이력이 한 트랜잭션에 남습니다.
-- 실행: Supabase 대시보드 SQL Editor에 붙여 넣거나 `supabase db push`.

create table if not exists public.blocked_words (
    id          bigint generated always as identity primary key,
    word        text        not null check (char_length(word) between 1 and 100),
    normalized  text        not null unique,     -- 비교용 (소문자, 공백·기호 제거)
    active      boolean     not null default true,
    note        text        not null default '' check (char_length(note) <= 200),
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now(),
    created_by  text        not null,
    updated_by  text        not null
);

create index if not exists blocked_words_active_idx on public.blocked_words (active);

-- 금칙어를 지워도 이력은 남도록 외래 키를 두지 않습니다.
create table if not exists public.blocked_word_events (
    id          bigint generated always as identity primary key,
    word_id     bigint      not null,
    action      text        not null check (action in ('create', 'update', 'delete')),
    actor       text        not null,
    before      jsonb,
    after       jsonb,
    created_at  timestamptz not null default now()
);

create index if not exists blocked_word_events_word_idx
    on public.blocked_word_events (word_id, id desc);

alter table public.blocked_words enable row level security;
alter table public.blocked_word_events enable row level security;

create or replace function public._blocked_word_snapshot(w public.blocked_words)
returns jsonb
language sql
immutable
as $$
    select jsonb_build_object('word', w.word, 'active', w.active, 'note', w.note);
$$;

-- 추가. 정규화 값이 겹치면 unique_violation(23505)
create or replace function public.admin_create_blocked_word(
    p_word text,
    p_normalized text,
    p_note text,
    p_active boolean,
    p_actor text
)
returns setof public.blocked_words
language plpgsql
as $$
declare
    r public.blocked_words;
begin
    insert into public.blocked_words (word, normalized, note, active, created_by, updated_by)
    values (p_word, p_normalized, coalesce(p_note, ''), coalesce(p_active, true), p_actor, p_actor)
    returning * into r;

    insert into public.blocked_word_events (word_id, action, actor, before, after)
    values (r.id, 'create', p_actor, null, public._blocked_word_snapshot(r));

    return next r;
end;
$$;

-- 수정. null인 인자는 바꾸지 않습니다. 없는 id면 빈 결과
create or replace function public.admin_update_blocked_word(
    p_id bigint,
    p_word text,
    p_normalized text,
    p_note text,
    p_active boolean,
    p_actor text
)
returns setof public.blocked_words
language plpgsql
as $$
declare
    old_row public.blocked_words;
    new_row public.blocked_words;
begin
    select * into old_row from public.blocked_words where id = p_id for update;
    if not found then
        return;
    end if;

    if p_word is null and p_normalized is null and p_note is null and p_active is null then
        return next old_row;
        return;
    end if;

    update public.blocked_words
       set word = coalesce(p_word, word),
           normalized = coalesce(p_normalized, normalized),
           note = coalesce(p_note, note),
           active = coalesce(p_active, active),
           updated_at = now(),
           updated_by = p_actor
     where id = p_id
    returning * into new_row;

    if public._blocked_word_snapshot(old_row) <> public._blocked_word_snapshot(new_row) then
        insert into public.blocked_word_events (word_id, action, actor, before, after)
        values (p_id, 'update', p_actor,
                public._blocked_word_snapshot(old_row), public._blocked_word_snapshot(new_row));
    end if;

    return next new_row;
end;
$$;

-- 삭제. 지웠으면 true, 없는 id면 false
create or replace function public.admin_delete_blocked_word(p_id bigint, p_actor text)
returns boolean
language plpgsql
as $$
declare
    old_row public.blocked_words;
begin
    delete from public.blocked_words where id = p_id returning * into old_row;
    if not found then
        return false;
    end if;

    insert into public.blocked_word_events (word_id, action, actor, before, after)
    values (p_id, 'delete', p_actor, public._blocked_word_snapshot(old_row), null);
    return true;
end;
$$;

-- 클라이언트 역할(anon, authenticated)이 함수를 직접 부르지 못하게 합니다 (API 서버만 사용).
do $$
declare
    fn text;
begin
    foreach fn in array array[
        'public.admin_create_blocked_word(text, text, text, boolean, text)',
        'public.admin_update_blocked_word(bigint, text, text, text, boolean, text)',
        'public.admin_delete_blocked_word(bigint, text)'
    ] loop
        execute format('revoke all on function %s from public', fn);
        if exists (select 1 from pg_roles where rolname = 'anon') then
            execute format('revoke all on function %s from anon', fn);
        end if;
        if exists (select 1 from pg_roles where rolname = 'authenticated') then
            execute format('revoke all on function %s from authenticated', fn);
        end if;
        if exists (select 1 from pg_roles where rolname = 'service_role') then
            execute format('grant execute on function %s to service_role', fn);
        end if;
    end loop;
end
$$;
