"""
금칙어 저장소

운영자가 관리자 화면에서 금칙어를 추가·수정·삭제합니다. 저장소는 인터페이스
(BlocklistStore) 하나에 구현 두 가지이고, 별 저장소와 같은 백엔드 설정
(STAR_STORE_BACKEND)을 따릅니다.

- SqliteBlocklistStore: 로컬 파일(또는 메모리) SQLite. 개발·테스트용.
- SupabaseBlocklistStore: Supabase(PostgreSQL). 테이블과 함수는
  supabase/migrations/0002_blocked_words.sql에 있습니다.

금칙어 레코드(dict) 필드:
    id(int), word(운영자가 적은 그대로), normalized(비교용, 유일), active(bool),
    note(메모), created_at, updated_at(ISO), created_by, updated_by(운영자 이름)

변경할 때마다 이력(blocked_word_events)을 같은 트랜잭션에서 남깁니다. 금칙어를
지워도 이력은 남습니다.
    id, word_id, action("create"|"update"|"delete"), actor, before, after(dict|None),
    created_at
"""

import asyncio
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol


class DuplicateWordError(Exception):
    """정규화한 값이 같은 금칙어가 이미 있습니다."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _snapshot(record: Optional[dict]) -> Optional[dict]:
    """이력에 남길 값 (운영자가 바꿀 수 있는 필드만)"""
    if record is None:
        return None
    return {"word": record["word"], "active": bool(record["active"]), "note": record["note"]}


class BlocklistStore(Protocol):
    async def active_words(self) -> list[str]:
        """켜져 있는 금칙어의 정규화 값 목록 (글 검사용)"""
        ...

    async def list_words(
        self, query: Optional[str], active: Optional[bool], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        """최근에 추가한 것부터. query는 적은 표현과 정규화 값에서 찾습니다."""
        ...

    async def get_word(self, word_id: int) -> Optional[dict]: ...

    async def create_word(
        self, word: str, normalized: str, note: str, active: bool, actor: str
    ) -> dict:
        """중복이면 DuplicateWordError"""
        ...

    async def update_word(
        self, word_id: int, changes: dict[str, Any], actor: str
    ) -> Optional[dict]:
        """changes: word, normalized, note, active 중 바꿀 것만. 없으면 None, 중복이면 DuplicateWordError"""
        ...

    async def delete_word(self, word_id: int, actor: str) -> bool: ...

    async def list_events(
        self, word_id: Optional[int], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        """변경 이력, 최신 먼저"""
        ...


_EDITABLE = ("word", "normalized", "note", "active")


class SqliteBlocklistStore:
    """SQLite 구현. path에 ":memory:"를 주면 테스트용 메모리 DB가 됩니다."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS blocked_words (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        word TEXT NOT NULL,
        normalized TEXT NOT NULL UNIQUE,
        active INTEGER NOT NULL DEFAULT 1,
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        updated_by TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS blocked_words_active_idx ON blocked_words (active);
    CREATE TABLE IF NOT EXISTS blocked_word_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        word_id INTEGER NOT NULL,
        action TEXT NOT NULL,
        actor TEXT NOT NULL,
        before TEXT,
        after TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS blocked_word_events_word_idx
        ON blocked_word_events (word_id, id DESC);
    """

    def __init__(self, path: str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(self._SCHEMA)
        self._lock = threading.Lock()

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _word(row: sqlite3.Row) -> dict:
        record = dict(row)
        record["active"] = bool(record["active"])
        return record

    @staticmethod
    def _event(row: sqlite3.Row) -> dict:
        record = dict(row)
        for key in ("before", "after"):
            record[key] = json.loads(record[key]) if record[key] else None
        return record

    def _get_locked(self, word_id: int) -> Optional[dict]:
        row = self._conn.execute("SELECT * FROM blocked_words WHERE id = ?", (word_id,)).fetchone()
        return self._word(row) if row else None

    def _log_locked(
        self, word_id: int, action: str, actor: str, before: Optional[dict], after: Optional[dict]
    ) -> None:
        self._conn.execute(
            "INSERT INTO blocked_word_events (word_id, action, actor, before, after, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                word_id,
                action,
                actor,
                json.dumps(_snapshot(before), ensure_ascii=False) if before else None,
                json.dumps(_snapshot(after), ensure_ascii=False) if after else None,
                _now_iso(),
            ),
        )

    # 읽기 ---------------------------------------------------------------

    def _active_sync(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT normalized FROM blocked_words WHERE active = 1 ORDER BY id"
            ).fetchall()
        return [r[0] for r in rows]

    async def active_words(self) -> list[str]:
        return await asyncio.to_thread(self._active_sync)

    def _list_sync(
        self, query: Optional[str], active: Optional[bool], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        where, params = [], []
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("(word LIKE ? ESCAPE '\\' OR normalized LIKE ? ESCAPE '\\')")
            params += [f"%{escaped}%", f"%{escaped}%"]
        if active is not None:
            where.append("active = ?")
            params.append(1 if active else 0)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM blocked_words {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, per_page, (page - 1) * per_page),
            ).fetchall()
            total = self._conn.execute(
                f"SELECT COUNT(*) FROM blocked_words {clause}", params
            ).fetchone()[0]
        return [self._word(r) for r in rows], total

    async def list_words(
        self, query: Optional[str], active: Optional[bool], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        return await asyncio.to_thread(self._list_sync, query, active, page, per_page)

    def _get_sync(self, word_id: int) -> Optional[dict]:
        with self._lock:
            return self._get_locked(word_id)

    async def get_word(self, word_id: int) -> Optional[dict]:
        return await asyncio.to_thread(self._get_sync, word_id)

    def _events_sync(
        self, word_id: Optional[int], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        clause, params = ("WHERE word_id = ?", [word_id]) if word_id is not None else ("", [])
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM blocked_word_events {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, per_page, (page - 1) * per_page),
            ).fetchall()
            total = self._conn.execute(
                f"SELECT COUNT(*) FROM blocked_word_events {clause}", params
            ).fetchone()[0]
        return [self._event(r) for r in rows], total

    async def list_events(
        self, word_id: Optional[int], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        return await asyncio.to_thread(self._events_sync, word_id, page, per_page)

    # 쓰기 ---------------------------------------------------------------

    def _create_sync(
        self, word: str, normalized: str, note: str, active: bool, actor: str
    ) -> dict:
        now = _now_iso()
        with self._lock, self._conn:
            try:
                cursor = self._conn.execute(
                    "INSERT INTO blocked_words (word, normalized, active, note, created_at, "
                    "updated_at, created_by, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (word, normalized, 1 if active else 0, note, now, now, actor, actor),
                )
            except sqlite3.IntegrityError as e:
                raise DuplicateWordError(normalized) from e
            record = self._get_locked(cursor.lastrowid)
            self._log_locked(record["id"], "create", actor, None, record)
            return record

    async def create_word(
        self, word: str, normalized: str, note: str, active: bool, actor: str
    ) -> dict:
        return await asyncio.to_thread(self._create_sync, word, normalized, note, active, actor)

    def _update_sync(self, word_id: int, changes: dict[str, Any], actor: str) -> Optional[dict]:
        changes = {k: v for k, v in changes.items() if k in _EDITABLE}
        with self._lock, self._conn:
            before = self._get_locked(word_id)
            if before is None:
                return None
            if "active" in changes:
                changes["active"] = 1 if changes["active"] else 0
            if not changes:
                return before
            sets = ", ".join(f"{k} = ?" for k in changes)
            try:
                self._conn.execute(
                    f"UPDATE blocked_words SET {sets}, updated_at = ?, updated_by = ? WHERE id = ?",
                    (*changes.values(), _now_iso(), actor, word_id),
                )
            except sqlite3.IntegrityError as e:
                raise DuplicateWordError(changes.get("normalized", "")) from e
            after = self._get_locked(word_id)
            if _snapshot(before) != _snapshot(after):
                self._log_locked(word_id, "update", actor, before, after)
            return after

    async def update_word(
        self, word_id: int, changes: dict[str, Any], actor: str
    ) -> Optional[dict]:
        return await asyncio.to_thread(self._update_sync, word_id, dict(changes), actor)

    def _delete_sync(self, word_id: int, actor: str) -> bool:
        with self._lock, self._conn:
            before = self._get_locked(word_id)
            if before is None:
                return False
            self._conn.execute("DELETE FROM blocked_words WHERE id = ?", (word_id,))
            self._log_locked(word_id, "delete", actor, before, None)
            return True

    async def delete_word(self, word_id: int, actor: str) -> bool:
        return await asyncio.to_thread(self._delete_sync, word_id, actor)


class SupabaseBlocklistStore:
    """
    Supabase(PostgreSQL) 구현

    쓰기는 이력과 함께 한 트랜잭션으로 처리하려고 SQL 함수(rpc)로 합니다.
    supabase-py 클라이언트는 동기라서 스레드로 넘겨 이벤트 루프를 막지 않습니다.
    """

    def __init__(self, client):
        self._client = client

    @staticmethod
    def _is_duplicate(error: Exception) -> bool:
        return getattr(error, "code", None) == "23505" or "23505" in str(error)

    @staticmethod
    def _first(res) -> Optional[dict]:
        data = res.data
        if isinstance(data, list):
            return data[0] if data else None
        return data or None

    def _active_sync(self) -> list[str]:
        res = (
            self._client.table("blocked_words")
            .select("normalized")
            .eq("active", True)
            .order("id")
            .execute()
        )
        return [r["normalized"] for r in res.data or []]

    async def active_words(self) -> list[str]:
        return await asyncio.to_thread(self._active_sync)

    def _list_sync(
        self, query: Optional[str], active: Optional[bool], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        offset = (page - 1) * per_page
        req = self._client.table("blocked_words").select("*", count="exact")
        if query:
            # PostgREST or() 문법에 쓰이는 문자는 빼고 찾습니다.
            safe = "".join(ch for ch in query if ch not in ",()*%\\\"'")
            if safe:
                req = req.or_(f"word.ilike.*{safe}*,normalized.ilike.*{safe}*")
        if active is not None:
            req = req.eq("active", active)
        res = req.order("id", desc=True).range(offset, offset + per_page - 1).execute()
        return list(res.data or []), res.count or 0

    async def list_words(
        self, query: Optional[str], active: Optional[bool], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        return await asyncio.to_thread(self._list_sync, query, active, page, per_page)

    def _get_sync(self, word_id: int) -> Optional[dict]:
        res = self._client.table("blocked_words").select("*").eq("id", word_id).limit(1).execute()
        return self._first(res)

    async def get_word(self, word_id: int) -> Optional[dict]:
        return await asyncio.to_thread(self._get_sync, word_id)

    def _events_sync(
        self, word_id: Optional[int], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        offset = (page - 1) * per_page
        req = self._client.table("blocked_word_events").select("*", count="exact")
        if word_id is not None:
            req = req.eq("word_id", word_id)
        res = req.order("id", desc=True).range(offset, offset + per_page - 1).execute()
        return list(res.data or []), res.count or 0

    async def list_events(
        self, word_id: Optional[int], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        return await asyncio.to_thread(self._events_sync, word_id, page, per_page)

    def _rpc(self, name: str, params: dict) -> Any:
        try:
            return self._client.rpc(name, params).execute()
        except Exception as e:
            if self._is_duplicate(e):
                raise DuplicateWordError(params.get("p_normalized") or "") from e
            raise

    def _create_sync(
        self, word: str, normalized: str, note: str, active: bool, actor: str
    ) -> dict:
        res = self._rpc(
            "admin_create_blocked_word",
            {
                "p_word": word,
                "p_normalized": normalized,
                "p_note": note,
                "p_active": active,
                "p_actor": actor,
            },
        )
        return self._first(res)

    async def create_word(
        self, word: str, normalized: str, note: str, active: bool, actor: str
    ) -> dict:
        return await asyncio.to_thread(self._create_sync, word, normalized, note, active, actor)

    def _update_sync(self, word_id: int, changes: dict[str, Any], actor: str) -> Optional[dict]:
        res = self._rpc(
            "admin_update_blocked_word",
            {
                "p_id": word_id,
                "p_word": changes.get("word"),
                "p_normalized": changes.get("normalized"),
                "p_note": changes.get("note"),
                "p_active": changes.get("active"),
                "p_actor": actor,
            },
        )
        return self._first(res)

    async def update_word(
        self, word_id: int, changes: dict[str, Any], actor: str
    ) -> Optional[dict]:
        return await asyncio.to_thread(self._update_sync, word_id, dict(changes), actor)

    def _delete_sync(self, word_id: int, actor: str) -> bool:
        res = self._rpc("admin_delete_blocked_word", {"p_id": word_id, "p_actor": actor})
        return bool(res.data)

    async def delete_word(self, word_id: int, actor: str) -> bool:
        return await asyncio.to_thread(self._delete_sync, word_id, actor)


def build_blocklist_store(settings) -> BlocklistStore:
    """별 저장소와 같은 백엔드를 씁니다."""
    if settings.star_store_backend == "supabase":
        if not settings.supabase_url or not settings.supabase_service_role_key:
            raise RuntimeError(
                "STAR_STORE_BACKEND=supabase에는 SUPABASE_URL과 "
                "SUPABASE_SERVICE_ROLE_KEY가 필요합니다."
            )
        from supabase import create_client

        client = create_client(settings.supabase_url, settings.supabase_service_role_key)
        return SupabaseBlocklistStore(client)
    return SqliteBlocklistStore(settings.star_store_sqlite_path)
