"""
영원히 남는 별 저장소

Redis는 살아 있는 별(수명이 있는 별)만 들고 있고, 점수가 기준에 닿아 영원히 남게 된
별은 여기로 옮겨집니다. 저장소는 인터페이스(StarStore) 하나에 구현 두 가지입니다.

- SqliteStarStore: 로컬 파일(또는 메모리) SQLite. 외부 서비스 없이 개발·테스트할 때 씁니다.
- SupabaseStarStore: Supabase(PostgreSQL). 테이블과 함수는
  supabase/migrations/0001_permanent_stars.sql에 있습니다.

별 레코드(dict) 필드:
    id, content_type, content, tags(list[str]), author_id, created_at(ISO),
    promoted_at(ISO), views, recommendations, reports, score, status
status는 "permanent"(공개) 또는 "blinded"(신고로 가려짐)입니다.
"""

import asyncio
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional, Protocol

ReactionKind = Literal["view", "recommend", "report"]

_COUNTER = {"view": "views", "recommend": "recommendations", "report": "reports"}


@dataclass
class ReactionResult:
    found: bool
    duplicate: bool = False
    views: int = 0
    recommendations: int = 0
    reports: int = 0
    score: int = 0
    status: str = ""
    newly_blinded: bool = False


class StarStore(Protocol):
    async def save_star(
        self, star: dict, reactions: list[tuple[str, ReactionKind]]
    ) -> None:
        """별과 그동안의 반응(익명 ID, 종류)을 저장합니다. 같은 별을 다시 저장해도 안전해야 합니다."""
        ...

    async def get_star(self, star_id: str) -> Optional[dict]: ...

    async def list_stars(self, page: int, per_page: int) -> tuple[list[dict], int]:
        """공개 중인(permanent) 별을 영구 승격된 순서(최신 먼저)로 돌려줍니다."""
        ...

    async def react(
        self,
        star_id: str,
        anon_id: str,
        kind: ReactionKind,
        blind_threshold: int,
    ) -> ReactionResult:
        """1인 1회 반응을 기록합니다. 블라인드된 별에는 신고만 받습니다."""
        ...

    async def delete_star(self, star_id: str) -> bool:
        """별과 반응 기록을 지웁니다(관리자 삭제). 있었으면 True."""
        ...

    async def list_for_admin(
        self, page: int, per_page: int, query: Optional[str], reported_only: bool
    ) -> tuple[list[dict], int]:
        """관리자용 목록: 블라인드된 별도 포함, 최근 승격순. query는 본문에 들어 있는 글자."""
        ...


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SqliteStarStore:
    """SQLite 구현. path에 ":memory:"를 주면 테스트용 메모리 DB가 됩니다."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS stars (
        id TEXT PRIMARY KEY,
        content_type TEXT NOT NULL DEFAULT 'text',
        content TEXT NOT NULL,
        tags TEXT NOT NULL DEFAULT '[]',
        author_id TEXT,
        created_at TEXT NOT NULL,
        promoted_at TEXT NOT NULL,
        views INTEGER NOT NULL DEFAULT 0,
        recommendations INTEGER NOT NULL DEFAULT 0,
        reports INTEGER NOT NULL DEFAULT 0,
        score INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'permanent'
    );
    CREATE INDEX IF NOT EXISTS stars_promoted_at_idx ON stars (status, promoted_at DESC);
    CREATE TABLE IF NOT EXISTS star_reactions (
        star_id TEXT NOT NULL REFERENCES stars(id) ON DELETE CASCADE,
        anon_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (star_id, anon_id, kind)
    );
    """

    def __init__(self, path: str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(self._SCHEMA)
        self._lock = threading.Lock()

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _row_to_star(row: sqlite3.Row) -> dict:
        star = dict(row)
        try:
            star["tags"] = json.loads(star.get("tags") or "[]")
        except ValueError:
            star["tags"] = []
        return star

    def _save_sync(self, star: dict, reactions: list[tuple[str, str]]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO stars (id, content_type, content, tags, author_id, created_at,
                                   promoted_at, views, recommendations, reports, score, status)
                VALUES (:id, :content_type, :content, :tags, :author_id, :created_at,
                        :promoted_at, :views, :recommendations, :reports, :score, :status)
                ON CONFLICT(id) DO NOTHING
                """,
                {**star, "tags": json.dumps(star.get("tags", []), ensure_ascii=False)},
            )
            now = _now_iso()
            self._conn.executemany(
                "INSERT OR IGNORE INTO star_reactions (star_id, anon_id, kind, created_at) "
                "VALUES (?, ?, ?, ?)",
                [(star["id"], anon_id, kind, now) for anon_id, kind in reactions],
            )

    async def save_star(self, star: dict, reactions: list[tuple[str, ReactionKind]]) -> None:
        await asyncio.to_thread(self._save_sync, star, list(reactions))

    def _get_sync(self, star_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM stars WHERE id = ?", (star_id,)).fetchone()
        return self._row_to_star(row) if row else None

    async def get_star(self, star_id: str) -> Optional[dict]:
        return await asyncio.to_thread(self._get_sync, star_id)

    def _delete_sync(self, star_id: str) -> bool:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM star_reactions WHERE star_id = ?", (star_id,))
            return self._conn.execute("DELETE FROM stars WHERE id = ?", (star_id,)).rowcount > 0

    async def delete_star(self, star_id: str) -> bool:
        return await asyncio.to_thread(self._delete_sync, star_id)

    def _admin_list_sync(
        self, page: int, per_page: int, query: Optional[str], reported_only: bool
    ) -> tuple[list[dict], int]:
        where, params = [], []
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("content LIKE ? ESCAPE '\\'")
            params.append(f"%{escaped}%")
        if reported_only:
            where.append("reports > 0")
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM stars {clause} ORDER BY promoted_at DESC, id DESC LIMIT ? OFFSET ?",
                (*params, per_page, (page - 1) * per_page),
            ).fetchall()
            total = self._conn.execute(f"SELECT COUNT(*) FROM stars {clause}", params).fetchone()[0]
        return [self._row_to_star(r) for r in rows], total

    async def list_for_admin(
        self, page: int, per_page: int, query: Optional[str], reported_only: bool
    ) -> tuple[list[dict], int]:
        return await asyncio.to_thread(
            self._admin_list_sync, page, per_page, query, reported_only
        )

    def _list_sync(self, page: int, per_page: int) -> tuple[list[dict], int]:
        offset = (page - 1) * per_page
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM stars WHERE status = 'permanent' "
                "ORDER BY promoted_at DESC, id DESC LIMIT ? OFFSET ?",
                (per_page, offset),
            ).fetchall()
            total = self._conn.execute(
                "SELECT COUNT(*) FROM stars WHERE status = 'permanent'"
            ).fetchone()[0]
        return [self._row_to_star(r) for r in rows], total

    async def list_stars(self, page: int, per_page: int) -> tuple[list[dict], int]:
        return await asyncio.to_thread(self._list_sync, page, per_page)

    def _react_sync(
        self, star_id: str, anon_id: str, kind: str, blind_threshold: int
    ) -> ReactionResult:
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM stars WHERE id = ?", (star_id,)).fetchone()
            if row is None:
                return ReactionResult(found=False)

            def result(r: sqlite3.Row, **extra) -> ReactionResult:
                return ReactionResult(
                    found=True,
                    views=r["views"],
                    recommendations=r["recommendations"],
                    reports=r["reports"],
                    score=r["score"],
                    status=r["status"],
                    **extra,
                )

            if row["status"] == "blinded" and kind != "report":
                return result(row)

            inserted = self._conn.execute(
                "INSERT OR IGNORE INTO star_reactions (star_id, anon_id, kind, created_at) "
                "VALUES (?, ?, ?, ?)",
                (star_id, anon_id, kind, _now_iso()),
            ).rowcount
            if not inserted:
                return result(row, duplicate=True)

            column = _COUNTER[kind]
            self._conn.execute(
                f"UPDATE stars SET {column} = {column} + 1 WHERE id = ?", (star_id,)
            )
            newly_blinded = False
            if kind == "report":
                reports = row["reports"] + 1
                if reports >= blind_threshold and row["status"] != "blinded":
                    self._conn.execute(
                        "UPDATE stars SET status = 'blinded' WHERE id = ?", (star_id,)
                    )
                    newly_blinded = True
            row = self._conn.execute("SELECT * FROM stars WHERE id = ?", (star_id,)).fetchone()
            return result(row, newly_blinded=newly_blinded)

    async def react(
        self, star_id: str, anon_id: str, kind: ReactionKind, blind_threshold: int
    ) -> ReactionResult:
        return await asyncio.to_thread(
            self._react_sync, star_id, anon_id, kind, blind_threshold
        )


class SupabaseStarStore:
    """
    Supabase(PostgreSQL) 구현

    API 서버만 이 테이블에 접근하므로 service role 키를 씁니다. 테이블에는 RLS를 켜고
    정책을 두지 않아 클라이언트(anon 키)는 직접 읽고 쓸 수 없습니다.
    supabase-py 클라이언트는 동기라서 스레드로 넘겨 이벤트 루프를 막지 않습니다.
    """

    def __init__(self, client):
        self._client = client

    @staticmethod
    def _normalize(row: dict) -> dict:
        star = dict(row)
        tags = star.get("tags")
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except ValueError:
                tags = []
        star["tags"] = tags or []
        return star

    def _save_sync(self, star: dict, reactions: list[tuple[str, str]]) -> None:
        self._client.table("stars").upsert(
            star, on_conflict="id", ignore_duplicates=True
        ).execute()
        if reactions:
            self._client.table("star_reactions").upsert(
                [{"star_id": star["id"], "anon_id": a, "kind": k} for a, k in reactions],
                on_conflict="star_id,anon_id,kind",
                ignore_duplicates=True,
            ).execute()

    async def save_star(self, star: dict, reactions: list[tuple[str, ReactionKind]]) -> None:
        await asyncio.to_thread(self._save_sync, star, list(reactions))

    def _get_sync(self, star_id: str) -> Optional[dict]:
        res = self._client.table("stars").select("*").eq("id", star_id).limit(1).execute()
        return self._normalize(res.data[0]) if res.data else None

    async def get_star(self, star_id: str) -> Optional[dict]:
        return await asyncio.to_thread(self._get_sync, star_id)

    def _delete_sync(self, star_id: str) -> bool:
        # star_reactions는 on delete cascade로 함께 지워집니다.
        res = self._client.table("stars").delete().eq("id", star_id).execute()
        return bool(res.data)

    async def delete_star(self, star_id: str) -> bool:
        return await asyncio.to_thread(self._delete_sync, star_id)

    def _admin_list_sync(
        self, page: int, per_page: int, query: Optional[str], reported_only: bool
    ) -> tuple[list[dict], int]:
        offset = (page - 1) * per_page
        req = self._client.table("stars").select("*", count="exact")
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            req = req.ilike("content", f"%{escaped}%")
        if reported_only:
            req = req.gt("reports", 0)
        res = (
            req.order("promoted_at", desc=True)
            .order("id", desc=True)
            .range(offset, offset + per_page - 1)
            .execute()
        )
        return [self._normalize(r) for r in res.data or []], res.count or 0

    async def list_for_admin(
        self, page: int, per_page: int, query: Optional[str], reported_only: bool
    ) -> tuple[list[dict], int]:
        return await asyncio.to_thread(
            self._admin_list_sync, page, per_page, query, reported_only
        )

    def _list_sync(self, page: int, per_page: int) -> tuple[list[dict], int]:
        offset = (page - 1) * per_page
        res = (
            self._client.table("stars")
            .select("*", count="exact")
            .eq("status", "permanent")
            .order("promoted_at", desc=True)
            .order("id", desc=True)
            .range(offset, offset + per_page - 1)
            .execute()
        )
        return [self._normalize(r) for r in res.data or []], res.count or 0

    async def list_stars(self, page: int, per_page: int) -> tuple[list[dict], int]:
        return await asyncio.to_thread(self._list_sync, page, per_page)

    def _react_sync(
        self, star_id: str, anon_id: str, kind: str, blind_threshold: int
    ) -> ReactionResult:
        res = self._client.rpc(
            "react_to_star",
            {
                "p_star_id": star_id,
                "p_anon_id": anon_id,
                "p_kind": kind,
                "p_blind_threshold": blind_threshold,
            },
        ).execute()
        row = (res.data or [None])[0]
        if not row or not row.get("r_found"):
            return ReactionResult(found=False)
        return ReactionResult(
            found=True,
            duplicate=bool(row["r_duplicate"]),
            views=row["r_views"],
            recommendations=row["r_recommendations"],
            reports=row["r_reports"],
            score=row["r_score"],
            status=row["r_status"],
            newly_blinded=bool(row["r_newly_blinded"]),
        )

    async def react(
        self, star_id: str, anon_id: str, kind: ReactionKind, blind_threshold: int
    ) -> ReactionResult:
        return await asyncio.to_thread(
            self._react_sync, star_id, anon_id, kind, blind_threshold
        )


def build_star_store(settings) -> StarStore:
    """설정에 맞는 저장소를 만듭니다."""
    if settings.star_store_backend == "supabase":
        if not settings.supabase_url or not settings.supabase_service_role_key:
            raise RuntimeError(
                "STAR_STORE_BACKEND=supabase에는 SUPABASE_URL과 "
                "SUPABASE_SERVICE_ROLE_KEY가 필요합니다."
            )
        from supabase import create_client

        client = create_client(settings.supabase_url, settings.supabase_service_role_key)
        return SupabaseStarStore(client)
    return SqliteStarStore(settings.star_store_sqlite_path)
