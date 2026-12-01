import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.lock = asyncio.Lock()

    async def open(self) -> None:
        self.connection = await aiosqlite.connect(self.path, isolation_level=None)
        self.connection.row_factory = aiosqlite.Row
        try:
            await self.connection.execute("PRAGMA journal_mode=WAL")
            await self.connection.execute("PRAGMA foreign_keys=ON")
            await self.connection.execute("PRAGMA busy_timeout=5000")
            row = await one(self.connection, "SELECT version_num FROM alembic_version")
            if not row or row["version_num"] != "0002":
                raise RuntimeError("Спочатку виконайте alembic upgrade head")
        except BaseException:
            await self.connection.close()
            raise

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        async with self.lock:
            await self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                await self.connection.commit()
            except BaseException:
                await self.connection.rollback()
                raise


async def one(conn: aiosqlite.Connection, sql: str, args: tuple = ()) -> aiosqlite.Row | None:
    async with conn.execute(sql, args) as cursor:
        return await cursor.fetchone()


async def many(conn: aiosqlite.Connection, sql: str, args: tuple = ()) -> list[dict]:
    async with conn.execute(sql, args) as cursor:
        return [dict(row) for row in await cursor.fetchall()]
