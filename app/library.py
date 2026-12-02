import asyncio
import json
import time
from pathlib import Path

from aiosqlite import Connection
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import Field

from app.auth import SESSION, identity
from app.db import many, one
from app.game import AVATAR_COUNT, Input, require, visible_images
from app.generation import policy

router = APIRouter(prefix="/api")


class Profile(Input):
    nickname: str = Field(min_length=1, max_length=32)
    avatar: int = Field(0, ge=0, lt=AVATAR_COUNT)


async def can_rename(conn: Connection, user_id: str) -> bool:
    playing = await one(
        conn,
        """SELECT 1 FROM rooms
        JOIN json_each(rooms.state, '$.players') AS player
        WHERE rooms.phase NOT IN ('lobby', 'finished')
        AND json_extract(player.value, '$.id') = ?
        LIMIT 1""",
        (user_id,),
    )
    return playing is None


@router.get("/me")
async def me(request: Request):
    app = request.app.state
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION))
        return {**user, "can_rename": await can_rename(conn, user["id"])}


@router.patch("/me")
async def update_me(request: Request, profile: Profile):
    app = request.app.state
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION))
        app.throttle.hit("profile", user["id"], 15, 60)
        rename_allowed = await can_rename(conn, user["id"])
        require(
            rename_allowed or profile.nickname == user["nickname"],
            "Змінити нік можна після завершення гри",
        )
        await conn.execute(
            "UPDATE users SET nickname=?,avatar=? WHERE id=?",
            (profile.nickname, profile.avatar, user["id"]),
        )
    return {**user, **profile.model_dump(), "can_rename": rename_allowed}


async def archived(conn, game: str, uid: str):
    return await one(
        conn,
        """SELECT g.* FROM games g JOIN participants p ON g.id=p.game
                              WHERE g.id=? AND p.user_id=?""",
        (game, uid),
    )


@router.get("/history")
async def history(request: Request, offset: int = 0):
    app = request.app.state
    require(0 <= offset <= 100000, "Некоректна сторінка", 422)
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        return await many(
            conn,
            """SELECT g.id,g.mode,g.finished FROM games g JOIN participants p
                                    ON g.id=p.game WHERE p.user_id=? ORDER BY g.finished DESC,g.id
                                    LIMIT 30 OFFSET ?""",
            (user["id"], offset),
        )


@router.get("/history/{game}")
async def game_history(request: Request, game: str):
    app = request.app.state
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        row = await archived(conn, game, user["id"])
        require(row is not None, "Гру не знайдено", 404)
        saved = json.loads(row["state"])
        favorites = await many(
            conn,
            """SELECT f.job FROM favorites f JOIN jobs j ON f.job=j.id
                                         WHERE f.user_id=? AND j.game=?""",
            (user["id"], game),
        )
        return {
            "id": game,
            "mode": row["mode"],
            "finished": row["finished"],
            "players": saved["players"],
            "chains": saved["chains"],
            "favorites": [f["job"] for f in favorites],
        }


async def can_view(conn, uid: str, job: str) -> tuple[bool, bool]:
    if len(job) != 32 or any(c not in "0123456789abcdef" for c in job):
        return False, False
    row = await one(conn, "SELECT room,game,user_id FROM jobs WHERE id=? AND state='success'", (job,))
    if not row:
        return False, False
    game = await archived(conn, row["game"], uid)
    if game and any(
        step["image"] == job for chain in json.loads(game["state"])["chains"] for step in chain
    ):
        return True, True
    current = await one(conn, "SELECT state FROM rooms WHERE code=?", (row["room"],))
    if not current:
        return False, False
    room = json.loads(current["state"])
    return bool(
        room["game"]
        and room["game"]["id"] == row["game"]
        and any(p["id"] == uid for p in room["players"])
        and job in visible_images(room, uid)
    ), False


@router.get("/images/{job}")
async def image(request: Request, job: str):
    app = request.app.state
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        app.throttle.hit("image", user["id"], 250, 60)
        allowed, _ = await can_view(conn, user["id"], job)
        require(allowed, "Зображення не знайдено", 404)
    target = app.images / f"{job}.webp"
    require(
        await asyncio.to_thread(lambda: target.is_file() and not target.is_symlink()),
        "Зображення не знайдено",
        404,
    )
    return FileResponse(target, media_type="image/webp")


@router.put("/favorites/{job}")
async def favorite(request: Request, job: str, saved: bool):
    app = request.app.state
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        app.throttle.hit("favorite", user["id"], 30, 60)
        _, archive = await can_view(conn, user["id"], job)
        require(archive, "Результат недоступний", 404)
        if saved:
            await conn.execute("INSERT OR IGNORE INTO favorites VALUES (?,?)", (user["id"], job))
        else:
            await conn.execute("DELETE FROM favorites WHERE user_id=? AND job=?", (user["id"], job))
    return {"saved": saved}


async def clean(app) -> None:
    while True:
        now = time.time()
        async with app.db.transaction() as conn:
            rules = await policy(conn)
            await conn.execute("DELETE FROM sessions WHERE expires<?", (now,))
            await conn.execute("DELETE FROM login_flows WHERE expires<?", (now,))
            await conn.execute("DELETE FROM invites WHERE expires<?", (now,))
            await conn.execute("DELETE FROM audit WHERE at<?", (now - 180 * 86400,))
            expired = now - rules["retention"] * 86400
            await conn.execute("DELETE FROM games WHERE finished<?", (expired,))
            refs: set[str] = set()
            for row in await many(conn, "SELECT state FROM games UNION ALL SELECT state FROM rooms"):
                state = json.loads(row["state"])
                game = state.get("game") if "phase" in state else state
                if game:
                    refs.update(s["image"] for c in game["chains"] for s in c if s["image"])
                    if state.get("phase") in {"generating", "editing"}:
                        refs.update(v["id"] for t in game["turns"].values() for v in t["variants"])
            jobs = await many(
                conn,
                """SELECT id FROM jobs WHERE created<? AND bytes>0
                                        AND state NOT IN ('queued','running')""",
                (now - 3600,),
            )
            for job in jobs:
                if job["id"] in refs:
                    continue
                path: Path = app.images / f"{job['id']}.webp"
                await asyncio.to_thread(path.unlink, missing_ok=True)
                await conn.execute("UPDATE jobs SET bytes=0 WHERE id=?", (job["id"],))
            stranded = await many(
                conn,
                """SELECT id FROM jobs
                WHERE state='failed' AND bytes=0 AND error='restarted' AND created<?""",
                (now - 3600,),
            )
            for job in stranded:
                await asyncio.to_thread((app.images / f"{job['id']}.webp").unlink, missing_ok=True)
            await conn.execute("DELETE FROM favorites WHERE job IN (SELECT id FROM jobs WHERE bytes=0)")
            await conn.execute("DELETE FROM jobs WHERE bytes=0 AND created<?", (now - 95 * 86400,))
        await asyncio.sleep(1800)
