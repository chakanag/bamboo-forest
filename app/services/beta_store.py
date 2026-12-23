"""
클로즈드 베타 저장소: 초대 코드와 의견(버그 신고·제안)

별 저장소 백엔드(sqlite/supabase)와 상관없이 항상 SQLite 파일 하나를 씁니다.
베타 동안만 쓰는 작은 데이터라 운영 서버 볼륨(/app/data)에 두고 백업 스크립트가 함께 챙깁니다.

초대 코드 레코드(dict)
    id, code(대문자, 유일), note, max_uses(0이면 무제한), uses, active(bool),
    expires_at(ISO 또는 None), created_at, created_by

의견 레코드(dict)
    id, kind("bug"|"idea"|"other"), message, page(보낸 화면 주소, 경로만),
    status("new"|"done"), created_at
    익명 ID·IP는 저장하지 않습니다 (누가 보냈는지 알 수 없음).
"""

import asyncio
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

# 헷갈리기 쉬운 글자(0/O, 1/I/L)는 뺀 대문자·숫자
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
GENERATED_CODE_LENGTH = 8


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_code(code: str) -> str:
    """사용자가 적은 코드를 비교용으로 바꿉니다 (앞뒤 공백, 하이픈, 대소문자 무시)."""
    return "".join(ch for ch in code.strip().upper() if ch.isalnum())


def generate_code(length: int = GENERATED_CODE_LENGTH) -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


class DuplicateCodeError(Exception):
    """같은 초대 코드가 이미 있습니다."""


class SqliteBetaStore:
    """SQLite 구현. path에 ":memory:"를 주면 테스트용 메모리 DB가 됩니다."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS invite_codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL UNIQUE,
        note TEXT NOT NULL DEFAULT '',
        max_uses INTEGER NOT NULL DEFAULT 0,
        uses INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        expires_at TEXT,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        message TEXT NOT NULL,
        page TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'new',
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS feedback_status_idx ON feedback (status, id DESC);
    CREATE INDEX IF NOT EXISTS feedback_created_idx ON feedback (created_at);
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

    # 상태 확인 -----------------------------------------------------------

    def _ping_sync(self) -> bool:
        with self._lock:
            self._conn.execute("SELECT 1").fetchone()
        return True

    async def ping(self) -> bool:
        return await asyncio.to_thread(self._ping_sync)

    # 초대 코드 -----------------------------------------------------------

    @staticmethod
    def _invite(row: sqlite3.Row) -> dict:
        record = dict(row)
        record["active"] = bool(record["active"])
        return record

    def _get_invite_locked(self, invite_id: int) -> Optional[dict]:
        row = self._conn.execute("SELECT * FROM invite_codes WHERE id = ?", (invite_id,)).fetchone()
        return self._invite(row) if row else None

    def _create_invite_sync(
        self,
        code: Optional[str],
        note: str,
        max_uses: int,
        expires_at: Optional[datetime],
        actor: str,
    ) -> dict:
        expires = expires_at.astimezone(timezone.utc).isoformat() if expires_at else None
        with self._lock, self._conn:
            # 코드를 정하지 않으면 겹치지 않을 때까지 새로 만듭니다.
            for _ in range(5 if code is None else 1):
                value = code or generate_code()
                try:
                    cursor = self._conn.execute(
                        "INSERT INTO invite_codes (code, note, max_uses, expires_at, created_at, "
                        "created_by) VALUES (?, ?, ?, ?, ?, ?)",
                        (value, note, max_uses, expires, _now().isoformat(), actor),
                    )
                    return self._get_invite_locked(cursor.lastrowid)
                except sqlite3.IntegrityError:
                    continue
        raise DuplicateCodeError(code or "")

    async def create_invite(
        self,
        code: Optional[str],
        note: str = "",
        max_uses: int = 0,
        expires_at: Optional[datetime] = None,
        actor: str = "관리자",
    ) -> dict:
        """code는 normalize_code를 거친 값이거나 None(자동 생성)입니다."""
        return await asyncio.to_thread(
            self._create_invite_sync, code, note, max_uses, expires_at, actor
        )

    def _list_invites_sync(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM invite_codes ORDER BY id DESC").fetchall()
        return [self._invite(r) for r in rows]

    async def list_invites(self) -> list[dict]:
        return await asyncio.to_thread(self._list_invites_sync)

    def _update_invite_sync(self, invite_id: int, changes: dict[str, Any]) -> Optional[dict]:
        allowed = {}
        for key in ("note", "max_uses", "active", "expires_at"):
            if key in changes:
                allowed[key] = changes[key]
        if "active" in allowed:
            allowed["active"] = 1 if allowed["active"] else 0
        if "expires_at" in allowed and isinstance(allowed["expires_at"], datetime):
            allowed["expires_at"] = allowed["expires_at"].astimezone(timezone.utc).isoformat()
        with self._lock, self._conn:
            if self._get_invite_locked(invite_id) is None:
                return None
            if allowed:
                sets = ", ".join(f"{k} = ?" for k in allowed)
                self._conn.execute(
                    f"UPDATE invite_codes SET {sets} WHERE id = ?", (*allowed.values(), invite_id)
                )
            return self._get_invite_locked(invite_id)

    async def update_invite(self, invite_id: int, changes: dict[str, Any]) -> Optional[dict]:
        """changes: note, max_uses, active, expires_at(None이면 만료 없음) 중 바꿀 것만"""
        return await asyncio.to_thread(self._update_invite_sync, invite_id, dict(changes))

    def _redeem_sync(self, code: str) -> bool:
        now = _now().isoformat()
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE invite_codes SET uses = uses + 1 "
                "WHERE code = ? AND active = 1 AND (max_uses = 0 OR uses < max_uses) "
                "AND (expires_at IS NULL OR expires_at > ?)",
                (code, now),
            )
            return cursor.rowcount == 1

    async def redeem_invite(self, code: str) -> bool:
        """쓸 수 있는 코드면 사용 횟수를 하나 올리고 True. 한 번에 한 요청만 올립니다."""
        normalized = normalize_code(code)
        if not normalized:
            return False
        return await asyncio.to_thread(self._redeem_sync, normalized)

    # 의견 ---------------------------------------------------------------

    def _add_feedback_sync(self, kind: str, message: str, page: str) -> dict:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "INSERT INTO feedback (kind, message, page, created_at) VALUES (?, ?, ?, ?)",
                (kind, message, page, _now().isoformat()),
            )
            row = self._conn.execute(
                "SELECT * FROM feedback WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return dict(row)

    async def add_feedback(self, kind: str, message: str, page: str = "") -> dict:
        return await asyncio.to_thread(self._add_feedback_sync, kind, message, page)

    def _list_feedback_sync(
        self, status: Optional[str], page: int, per_page: int
    ) -> tuple[list[dict], int]:
        clause, params = ("WHERE status = ?", [status]) if status else ("", [])
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM feedback {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, per_page, (page - 1) * per_page),
            ).fetchall()
            total = self._conn.execute(
                f"SELECT COUNT(*) FROM feedback {clause}", params
            ).fetchone()[0]
        return [dict(r) for r in rows], total

    async def list_feedback(
        self, status: Optional[str] = None, page: int = 1, per_page: int = 50
    ) -> tuple[list[dict], int]:
        """최신 먼저"""
        return await asyncio.to_thread(self._list_feedback_sync, status, page, per_page)

    def _set_feedback_status_sync(self, feedback_id: int, status: str) -> Optional[dict]:
        with self._lock, self._conn:
            self._conn.execute("UPDATE feedback SET status = ? WHERE id = ?", (status, feedback_id))
            row = self._conn.execute(
                "SELECT * FROM feedback WHERE id = ?", (feedback_id,)
            ).fetchone()
        return dict(row) if row else None

    async def set_feedback_status(self, feedback_id: int, status: str) -> Optional[dict]:
        return await asyncio.to_thread(self._set_feedback_status_sync, feedback_id, status)

    def _delete_feedback_sync(self, feedback_id: int) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute("DELETE FROM feedback WHERE id = ?", (feedback_id,))
            return cursor.rowcount == 1

    async def delete_feedback(self, feedback_id: int) -> bool:
        return await asyncio.to_thread(self._delete_feedback_sync, feedback_id)

    def _purge_sync(self, older_than_days: int) -> int:
        cutoff = (_now() - timedelta(days=older_than_days)).isoformat()
        with self._lock, self._conn:
            cursor = self._conn.execute("DELETE FROM feedback WHERE created_at < ?", (cutoff,))
            return cursor.rowcount

    async def purge_feedback(self, older_than_days: int) -> int:
        """보관 기간이 지난 의견을 지우고 지운 수를 돌려줍니다. 0 이하면 지우지 않습니다."""
        if older_than_days <= 0:
            return 0
        return await asyncio.to_thread(self._purge_sync, older_than_days)


def build_beta_store(settings) -> SqliteBetaStore:
    return SqliteBetaStore(settings.beta_store_sqlite_path)
