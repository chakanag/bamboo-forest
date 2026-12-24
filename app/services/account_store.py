"""
계정 저장소 (선택 가입)

별 저장소 백엔드(sqlite/supabase)와 상관없이 항상 SQLite 파일 하나를 씁니다. 운영 서버
볼륨(/app/data)에 두므로 백업 스크립트가 함께 챙깁니다.

이름·이메일·전화번호는 받지 않습니다. 저장하는 것:
- accounts            계정 ID, 대표 익명 ID, 패스키용 임의 식별값, 복구 코드 해시
- account_identities  이 계정에 이어진 익명 ID들 (익명 ID 하나는 계정 하나에만)
- account_passkeys    패스키 공개 키 (비밀 키는 사용자의 기기·암호 관리자에만 있음)
- account_sessions    로그인한 기기의 세션 토큰 해시
- account_erasures    탈퇴한 익명 ID의 흔적 지우기 할 일 (끝나면 사라짐)

이어진 익명 ID의 옛 익명 토큰(v1)은 더 받지 않습니다(is_claimed). 그래서 가입 전 토큰 사본이
어딘가 남아 있어도 그 사람 행세를 할 수 없고, 다른 계정이 그 ID를 가져갈 수도 없습니다.
"""

import asyncio
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, TypeVar

T = TypeVar("T")

# 마지막 사용 시각은 이 간격보다 오래됐을 때만 고칩니다 (요청마다 쓰지 않도록).
_TOUCH_INTERVAL = timedelta(hours=12)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AnonIdClaimed(Exception):
    """이미 다른(또는 이) 계정에 이어진 익명 ID입니다."""


class PasskeyExists(Exception):
    """이미 등록된 패스키입니다."""


@dataclass(frozen=True)
class NewPasskey:
    credential_id: str  # base64url
    public_key: bytes
    sign_count: int
    synced: bool


@dataclass(frozen=True)
class AccountSession:
    account_id: str
    main_anon_id: str
    token_hash: str
    verified_at: datetime


class SqliteAccountStore:
    """SQLite 구현. path에 ":memory:"를 주면 테스트용 메모리 DB가 됩니다."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS accounts (
        id TEXT PRIMARY KEY,
        main_anon_id TEXT NOT NULL UNIQUE,
        user_handle BLOB NOT NULL UNIQUE,
        recovery_hash TEXT NOT NULL UNIQUE,
        recovery_created_at TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS account_identities (
        anon_id TEXT PRIMARY KEY,
        account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        linked_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS account_identities_account_idx ON account_identities (account_id);
    CREATE TABLE IF NOT EXISTS account_passkeys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        credential_id TEXT NOT NULL UNIQUE,
        public_key BLOB NOT NULL,
        sign_count INTEGER NOT NULL DEFAULT 0,
        synced INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        last_used_at TEXT
    );
    CREATE INDEX IF NOT EXISTS account_passkeys_account_idx ON account_passkeys (account_id);
    CREATE TABLE IF NOT EXISTS account_sessions (
        token_hash TEXT PRIMARY KEY,
        account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        verified_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS account_sessions_account_idx ON account_sessions (account_id);
    CREATE TABLE IF NOT EXISTS account_erasures (
        anon_id TEXT PRIMARY KEY,
        delete_stars INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    """

    def __init__(self, path: str = ":memory:", session_days: int = 180):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(self._SCHEMA)
        self._lock = threading.Lock()
        self._session_ttl = timedelta(days=session_days)

    def close(self) -> None:
        self._conn.close()

    async def _run(self, work: Callable[[sqlite3.Connection], T]) -> T:
        """work를 트랜잭션 하나로 묶어 스레드에서 돌립니다. 예외가 나면 모두 되돌립니다."""

        def locked() -> T:
            with self._lock, self._conn:
                return work(self._conn)

        return await asyncio.to_thread(locked)

    async def ping(self) -> bool:
        return await self._run(lambda c: c.execute("SELECT 1").fetchone() is not None)

    # 가입 ---------------------------------------------------------------

    @staticmethod
    def _claimed(conn: sqlite3.Connection, anon_id: str) -> bool:
        return (
            conn.execute(
                "SELECT 1 FROM account_identities WHERE anon_id = ? "
                "UNION ALL SELECT 1 FROM account_erasures WHERE anon_id = ? LIMIT 1",
                (anon_id, anon_id),
            ).fetchone()
            is not None
        )

    @staticmethod
    def _insert_passkey(
        conn: sqlite3.Connection, account_id: str, passkey: NewPasskey, now: str
    ) -> None:
        try:
            conn.execute(
                "INSERT INTO account_passkeys (account_id, credential_id, public_key, sign_count, "
                "synced, created_at, last_used_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    account_id,
                    passkey.credential_id,
                    passkey.public_key,
                    passkey.sign_count,
                    int(passkey.synced),
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise PasskeyExists from exc

    @staticmethod
    def _insert_session(
        conn: sqlite3.Connection, account_id: str, token_hash: str, now: str
    ) -> None:
        conn.execute(
            "INSERT INTO account_sessions (token_hash, account_id, created_at, last_seen_at, "
            "verified_at) VALUES (?, ?, ?, ?, ?)",
            (token_hash, account_id, now, now, now),
        )

    async def create_account(
        self,
        anon_id: str,
        recovery_hash: str,
        session_hash: str,
        user_handle: Optional[bytes] = None,
        passkey: Optional[NewPasskey] = None,
    ) -> str:
        """
        익명 ID 하나로 계정을 만들고 이 기기를 로그인 상태로 둡니다. 계정 ID를 돌려줍니다.
        이미 이어진 익명 ID면 AnonIdClaimed, 이미 등록된 패스키면 PasskeyExists입니다.
        """

        def work(conn: sqlite3.Connection) -> str:
            if self._claimed(conn, anon_id):
                raise AnonIdClaimed
            account_id = f"acct_{secrets.token_hex(12)}"
            now = _now().isoformat()
            conn.execute(
                "INSERT INTO accounts (id, main_anon_id, user_handle, recovery_hash, "
                "recovery_created_at, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    account_id,
                    anon_id,
                    user_handle or secrets.token_bytes(32),
                    recovery_hash,
                    now,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO account_identities (anon_id, account_id, linked_at) VALUES (?, ?, ?)",
                (anon_id, account_id, now),
            )
            if passkey:
                self._insert_passkey(conn, account_id, passkey, now)
            self._insert_session(conn, account_id, session_hash, now)
            return account_id

        return await self._run(work)

    # 익명 ID ------------------------------------------------------------

    async def is_claimed(self, anon_id: str) -> bool:
        """계정에 이어졌거나 탈퇴 처리 중인 익명 ID인지. 그러면 옛 익명 토큰은 받지 않습니다."""
        return await self._run(lambda c: self._claimed(c, anon_id))

    async def link_identity(self, account_id: str, anon_id: str) -> bool:
        """익명 ID를 계정에 잇습니다. 이미 어딘가에 이어졌으면 아무것도 바꾸지 않고 False."""

        def work(conn: sqlite3.Connection) -> bool:
            if self._claimed(conn, anon_id):
                return False
            conn.execute(
                "INSERT INTO account_identities (anon_id, account_id, linked_at) VALUES (?, ?, ?)",
                (anon_id, account_id, _now().isoformat()),
            )
            return True

        return await self._run(work)

    async def identities_with(self, anon_id: str) -> frozenset[str]:
        """이 익명 ID와 같은 계정에 이어진 모든 익명 ID. 계정이 없으면 자기 자신만입니다."""

        def work(conn: sqlite3.Connection) -> frozenset[str]:
            rows = conn.execute(
                "SELECT anon_id FROM account_identities WHERE account_id = "
                "(SELECT account_id FROM account_identities WHERE anon_id = ?)",
                (anon_id,),
            ).fetchall()
            return frozenset(r["anon_id"] for r in rows) | {anon_id}

        return await self._run(work)

    # 세션 ---------------------------------------------------------------

    async def create_session(self, account_id: str, token_hash: str) -> None:
        await self._run(
            lambda c: self._insert_session(c, account_id, token_hash, _now().isoformat())
        )

    async def get_session(self, token_hash: str) -> Optional[AccountSession]:
        """쓸 수 있는 세션이면 돌려주고 마지막 사용 시각을 고칩니다. 오래 안 쓴 세션은 지웁니다."""

        def work(conn: sqlite3.Connection) -> Optional[AccountSession]:
            row = conn.execute(
                "SELECT s.*, a.main_anon_id FROM account_sessions s "
                "JOIN accounts a ON a.id = s.account_id WHERE s.token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            now = _now()
            last_seen = datetime.fromisoformat(row["last_seen_at"])
            if last_seen + self._session_ttl <= now:
                conn.execute("DELETE FROM account_sessions WHERE token_hash = ?", (token_hash,))
                return None
            if now - last_seen > _TOUCH_INTERVAL:
                conn.execute(
                    "UPDATE account_sessions SET last_seen_at = ? WHERE token_hash = ?",
                    (now.isoformat(), token_hash),
                )
            return AccountSession(
                account_id=row["account_id"],
                main_anon_id=row["main_anon_id"],
                token_hash=token_hash,
                verified_at=datetime.fromisoformat(row["verified_at"]),
            )

        return await self._run(work)

    async def mark_verified(self, token_hash: str) -> None:
        """본인 확인을 다시 했음을 세션에 적습니다."""
        await self._run(
            lambda c: c.execute(
                "UPDATE account_sessions SET verified_at = ? WHERE token_hash = ?",
                (_now().isoformat(), token_hash),
            )
        )

    async def delete_session(self, token_hash: str) -> None:
        await self._run(
            lambda c: c.execute("DELETE FROM account_sessions WHERE token_hash = ?", (token_hash,))
        )

    async def delete_other_sessions(self, account_id: str, keep_hash: str) -> int:
        """이 기기를 뺀 나머지 기기를 로그아웃합니다. 로그아웃한 수를 돌려줍니다."""
        return await self._run(
            lambda c: c.execute(
                "DELETE FROM account_sessions WHERE account_id = ? AND token_hash <> ?",
                (account_id, keep_hash),
            ).rowcount
        )

    async def purge_sessions(self) -> int:
        """오래 안 쓴 세션을 지웁니다."""
        cutoff = (_now() - self._session_ttl).isoformat()
        return await self._run(
            lambda c: c.execute(
                "DELETE FROM account_sessions WHERE last_seen_at <= ?", (cutoff,)
            ).rowcount
        )

    # 패스키 -------------------------------------------------------------

    async def find_passkey(self, credential_id: str) -> Optional[dict]:
        """로그인할 때: 패스키 레코드와 그 계정의 user_handle"""

        def work(conn: sqlite3.Connection) -> Optional[dict]:
            row = conn.execute(
                "SELECT p.*, a.user_handle FROM account_passkeys p "
                "JOIN accounts a ON a.id = p.account_id WHERE p.credential_id = ?",
                (credential_id,),
            ).fetchone()
            return dict(row) if row else None

        return await self._run(work)

    async def list_passkeys(self, account_id: str) -> list[dict]:
        def work(conn: sqlite3.Connection) -> list[dict]:
            rows = conn.execute(
                "SELECT id, credential_id, synced, created_at, last_used_at "
                "FROM account_passkeys WHERE account_id = ? ORDER BY id",
                (account_id,),
            ).fetchall()
            return [{**dict(r), "synced": bool(r["synced"])} for r in rows]

        return await self._run(work)

    async def add_passkey(self, account_id: str, passkey: NewPasskey) -> None:
        await self._run(
            lambda c: self._insert_passkey(c, account_id, passkey, _now().isoformat())
        )

    async def touch_passkey(self, passkey_id: int, sign_count: int, synced: bool) -> None:
        await self._run(
            lambda c: c.execute(
                "UPDATE account_passkeys SET sign_count = ?, synced = ?, last_used_at = ? "
                "WHERE id = ?",
                (sign_count, int(synced), _now().isoformat(), passkey_id),
            )
        )

    async def delete_passkey(self, account_id: str, passkey_id: int) -> bool:
        return await self._run(
            lambda c: c.execute(
                "DELETE FROM account_passkeys WHERE id = ? AND account_id = ?",
                (passkey_id, account_id),
            ).rowcount
            == 1
        )

    # 계정·복구 코드 ------------------------------------------------------

    async def find_by_recovery(self, recovery_hash: str) -> Optional[str]:
        """복구 코드 해시가 맞는 계정 ID"""

        def work(conn: sqlite3.Connection) -> Optional[str]:
            row = conn.execute(
                "SELECT id FROM accounts WHERE recovery_hash = ?", (recovery_hash,)
            ).fetchone()
            return row["id"] if row else None

        return await self._run(work)

    async def set_recovery(self, account_id: str, recovery_hash: str) -> None:
        """새 복구 코드로 바꿉니다. 이전 코드는 바로 못 쓰게 됩니다."""
        await self._run(
            lambda c: c.execute(
                "UPDATE accounts SET recovery_hash = ?, recovery_created_at = ? WHERE id = ?",
                (recovery_hash, _now().isoformat(), account_id),
            )
        )

    async def get_account(self, account_id: str) -> Optional[dict]:
        """계정 정보: created_at, recovery_created_at, user_handle, sessions(로그인한 기기 수)"""
        cutoff = (_now() - self._session_ttl).isoformat()

        def work(conn: sqlite3.Connection) -> Optional[dict]:
            row = conn.execute(
                "SELECT a.*, (SELECT COUNT(*) FROM account_sessions s WHERE s.account_id = a.id "
                "AND s.last_seen_at > ?) AS sessions FROM accounts a WHERE a.id = ?",
                (cutoff, account_id),
            ).fetchone()
            return dict(row) if row else None

        return await self._run(work)

    async def delete_account(self, account_id: str, delete_stars: bool) -> list[str]:
        """
        계정과 패스키·세션을 지우고, 이어져 있던 익명 ID를 흔적 지우기 할 일로 옮깁니다.
        실제 별 정리는 account_erase가 합니다. 옮긴 익명 ID를 돌려줍니다.
        """

        def work(conn: sqlite3.Connection) -> list[str]:
            ids = [
                r["anon_id"]
                for r in conn.execute(
                    "SELECT anon_id FROM account_identities WHERE account_id = ?", (account_id,)
                )
            ]
            now = _now().isoformat()
            conn.executemany(
                "INSERT OR REPLACE INTO account_erasures (anon_id, delete_stars, created_at) "
                "VALUES (?, ?, ?)",
                [(anon_id, int(delete_stars), now) for anon_id in ids],
            )
            conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            return ids

        return await self._run(work)

    # 탈퇴한 익명 ID의 흔적 지우기 ------------------------------------------

    async def pending_erasures(self, older_than_seconds: int = 0) -> list[tuple[str, bool]]:
        cutoff = (_now() - timedelta(seconds=older_than_seconds)).isoformat()

        def work(conn: sqlite3.Connection) -> list[tuple[str, bool]]:
            rows = conn.execute(
                "SELECT anon_id, delete_stars FROM account_erasures WHERE created_at <= ?",
                (cutoff,),
            ).fetchall()
            return [(r["anon_id"], bool(r["delete_stars"])) for r in rows]

        return await self._run(work)

    async def finish_erasures(self, anon_ids: list[str]) -> None:
        await self._run(
            lambda c: c.executemany(
                "DELETE FROM account_erasures WHERE anon_id = ?", [(a,) for a in anon_ids]
            )
        )


def build_account_store(settings) -> SqliteAccountStore:
    return SqliteAccountStore(settings.account_store_sqlite_path, settings.account_session_days)
