import asyncio
import base64
import json
import secrets
import shutil
import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from app.auth import SESSION, digest, identity
from app.db import many, one
from app.game import Input, require
from app.gateway import GenerationError
from app.generation import catalog, policy, reserve
from app.storage import normalize_image

router = APIRouter(prefix="/api/admin")


class Access(Input):
    status: Literal["approved", "pending", "rejected", "suspended"] | None = None
    revoke: bool = False


class Display(Input):
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=250)
    order: int = Field(100, ge=0, le=999)


class Probe(Input):
    model: str = Field(min_length=1, max_length=50)
    prompt: str = Field(min_length=1, max_length=1000)
    confirmed: Literal[True]


class Limits(Input):
    daily: int = Field(350, ge=0, le=100000)
    monthly: int = Field(6000, ge=0, le=1000000)
    user: int = Field(80, ge=0, le=100000)
    room: int = Field(350, ge=0, le=100000)
    model: int = Field(350, ge=0, le=100000)
    provider: int = Field(350, ge=0, le=100000)
    parallel: int = Field(8, ge=1, le=24)
    rooms: int = Field(40, ge=1, le=100)
    budget: int = Field(0, ge=0, le=100_000_000)
    retention: int = Field(30, ge=1, le=365)
    disabled: list[str] = Field(default_factory=list, max_length=40)
    providers: list[str] = Field(default_factory=list, max_length=20)
    estimates: dict[str, int] = Field(default_factory=dict, max_length=40)
    display: dict[str, Display] = Field(default_factory=dict, max_length=40)
    default: str = "z-image"


async def actor(conn, request: Request, write: bool = False) -> dict:
    user = await identity(conn, request.cookies.get(SESSION), "admin")
    if write:
        request.app.state.throttle.hit("admin", user["id"], 45, 60)
    return user


async def audit(conn, user: str, action: str, target: str, before, after) -> None:
    await conn.execute(
        """INSERT INTO audit(user_id,action,target,previous,current,at) VALUES (?,?,?,?,?,?)""",
        (user, action, target, json.dumps(before), json.dumps(after), time.time()),
    )


@router.get("")
async def dashboard(request: Request, offset: int = 0):
    app = request.app.state
    require(0 <= offset <= 100000, "Некоректна сторінка", 422)
    async with app.db.transaction() as conn:
        await actor(conn, request)
        rules = await policy(conn)
        usage = await many(
            conn,
            """SELECT state,count(*) AS total,sum(estimate) AS estimated_micro_usd,
                                   sum(created>=?) AS today FROM jobs
                                   WHERE created>=strftime('%s','now','start of month') GROUP BY state""",
            (time.time() // 86400 * 86400,),
        )
        result = {
            "users": await many(
                conn,
                """SELECT id, nickname, status, role FROM users
                                         ORDER BY status='pending' DESC,id LIMIT 100 OFFSET ?""",
                (offset,),
            ),
            "counts": await many(conn, "SELECT status,count(*) AS total FROM users GROUP BY status"),
            "rooms": await many(conn, "SELECT phase,count(*) AS total FROM rooms GROUP BY phase"),
            "online": len({user for room in app.events.online.values() for user in room}),
            "usage": usage,
            "limits": rules,
            "models": await catalog(conn, app, rules),
            "audit": await many(conn, "SELECT * FROM audit ORDER BY id DESC LIMIT 50"),
            "errors": await many(
                conn,
                """SELECT id,provider,model,error,created FROM jobs
                                         WHERE error IS NOT NULL ORDER BY created DESC LIMIT 40""",
            ),
        }
    result["disk_used"] = (await asyncio.to_thread(shutil.disk_usage, app.images)).used
    return result


@router.patch("/users/{user_id}")
async def access(request: Request, user_id: str, change: Access):
    app = request.app.state
    async with app.db.transaction() as conn:
        admin = await actor(conn, request, True)
        target = await one(conn, "SELECT status,role FROM users WHERE id=?", (user_id,))
        require(target is not None, "Користувача не знайдено", 404)
        require(target["role"] != "admin", "Зміни адміністратора виконуються в конфігурації")
        if change.status:
            await conn.execute("UPDATE users SET status=? WHERE id=?", (change.status, user_id))
        if change.revoke or change.status in {"rejected", "suspended"}:
            await conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        await audit(conn, admin["id"], "access", user_id, target["status"], change.model_dump())
    app.events.notify()
    return {"ok": True}


@router.post("/invites")
async def invite(request: Request):
    app = request.app.state
    token = secrets.token_urlsafe(32)
    async with app.db.transaction() as conn:
        admin = await actor(conn, request, True)
        expires = int(time.time()) + 86400
        await conn.execute(
            "INSERT INTO invites VALUES (?,?,NULL,?)", (digest(token), expires, admin["id"])
        )
        await audit(conn, admin["id"], "invite", "one-time", None, expires)
    return {"link": f"{app.settings.origin}/#invite={token}", "expires": expires}


@router.put("/limits")
async def limits(request: Request, new: Limits):
    app = request.app.state
    data = new.model_dump()
    require(
        not (set(new.disabled) | set(new.estimates) | set(new.display) | {new.default})
        - app.gateway.models.keys()
        and not set(new.providers) - {m.provider for m in app.gateway.models.values()}
        and all(0 <= value <= 10_000_000 for value in new.estimates.values()),
        "Некоректний каталог",
        422,
    )
    async with app.db.transaction() as conn:
        admin = await actor(conn, request, True)
        old = await policy(conn)
        await conn.execute(
            """INSERT INTO settings VALUES ('generation',?)
                              ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            (json.dumps(data),),
        )
        await audit(conn, admin["id"], "limits", "generation", old, data)
    app.events.notify()
    return data


@router.post("/test")
async def test_model(request: Request, probe: Probe):
    app = request.app.state
    async with app.db.transaction() as conn:
        admin = await actor(conn, request, True)
        app.throttle.hit("admin-test", admin["id"], 8, 60)
        job = await reserve(conn, app, "admin", None, admin["id"], probe.model, probe.prompt)
        await conn.execute("UPDATE jobs SET state='running' WHERE id=?", (job,))
        await audit(conn, admin["id"], "test", probe.model, None, job)
    started = time.monotonic()
    code = None
    data = None
    inference_seconds = None
    try:
        async with asyncio.timeout(90):
            model = app.gateway.models[probe.model]
            rendered = await app.gateway.generate(model, probe.prompt)
            inference_seconds = rendered.inference_seconds
            data = await asyncio.to_thread(normalize_image, rendered.content)
    except GenerationError as exc:
        code = exc.code
    except TimeoutError:
        code = "timeout"
    except asyncio.CancelledError:
        code = "interrupted"
        raise
    finally:
        elapsed = time.monotonic() - started
        async with app.db.transaction() as conn:
            await conn.execute(
                "UPDATE jobs SET state=?,latency=?,error=?,inference_seconds=? WHERE id=?",
                ("success" if data else "failed", elapsed, code, inference_seconds, job),
            )
    async with app.db.transaction() as conn:
        await actor(conn, request)
    return {
        "image": base64.b64encode(data).decode() if data else None,
        "error": code,
        "seconds": elapsed,
    }
