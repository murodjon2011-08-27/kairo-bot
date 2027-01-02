"""Foydalanuvchilar bazasi: DATABASE_URL bo'lsa PostgreSQL, bo'lmasa SQLite fayli."""

import asyncio
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

SCHEMA = """CREATE TABLE IF NOT EXISTS users (
    id BIGINT PRIMARY KEY,
    name TEXT NOT NULL,
    username TEXT,
    joined_at BIGINT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
)"""

# joined_at yangilanmaydi: birinchi qo'shilgan vaqt saqlanib qoladi
UPSERT = """INSERT INTO users (id, name, username, joined_at) VALUES ($1, $2, $3, $4)
ON CONFLICT (id) DO UPDATE SET name = excluded.name, username = excluded.username, active = 1"""


@dataclass(frozen=True, slots=True)
class User:
    id: int
    name: str
    username: str | None
    joined_at: datetime


def _clean_dsn(dsn: str) -> str:
    """asyncpg tushunmaydigan channel_binding parametrini olib tashlaydi."""
    parts = urlsplit(dsn)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "channel_binding"]
    return urlunsplit(parts._replace(query=urlencode(query)))


class UserStore:
    def __init__(self, dsn: str | None, path: str) -> None:
        self._dsn = _clean_dsn(dsn) if dsn else None
        self._path = path
        self._pool: asyncpg.Pool | None = None

    @property
    def persistent(self) -> bool:
        return self._dsn is not None

    async def open(self) -> None:
        if self._dsn:
            # statement_cache_size=0: pooler (PgBouncer) bilan ishlashi uchun
            self._pool = await asyncpg.create_pool(
                self._dsn, min_size=0, max_size=3, statement_cache_size=0
            )
        await self._run(SCHEMA)

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()

    async def _run(self, sql: str, *args: object) -> list[tuple]:
        if self._pool:
            return [tuple(row) for row in await self._pool.fetch(sql, *args)]

        def work() -> list[tuple]:
            with closing(sqlite3.connect(self._path)) as db, db:
                params = {str(i): value for i, value in enumerate(args, 1)}
                return db.execute(sql, params).fetchall()

        return await asyncio.to_thread(work)

    async def add(self, user_id: int, name: str, username: str | None) -> None:
        now = int(datetime.now(timezone.utc).timestamp())
        await self._run(UPSERT, user_id, name, username, now)

    async def count(self) -> int:
        return (await self._run("SELECT COUNT(*) FROM users"))[0][0]

    async def page(self, offset: int, limit: int) -> list[User]:
        rows = await self._run(
            "SELECT id, name, username, joined_at FROM users "
            "ORDER BY joined_at DESC, id LIMIT $1 OFFSET $2",
            limit,
            offset,
        )
        return [User(r[0], r[1], r[2], datetime.fromtimestamp(r[3], timezone.utc)) for r in rows]

    async def active_ids(self) -> list[int]:
        return [row[0] for row in await self._run("SELECT id FROM users WHERE active = 1")]

    async def deactivate(self, user_id: int) -> None:
        await self._run("UPDATE users SET active = 0 WHERE id = $1", user_id)
