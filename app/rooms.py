import asyncio
import json
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.auth import SESSION, identity
from app.db import many, one
from app.game import (
    ACTIVE_PHASES,
    IMAGE_PHASES,
    TEXT_PHASES,
    Action,
    RoomSettings,
    advance,
    load_room,
    member,
    new_room,
    options,
    previous,
    require,
    reveal,
    save_room,
    snapshot,
    start,
    visible_images,
)
from app.generation import availability, catalog, perform, policy, reserve

router = APIRouter()
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def room_code(code: str) -> str:
    code = code.upper()
    require(len(code) == 7 and all(c in ALPHABET for c in code), "Кімнату не знайдено", 404)
    return code


async def view(conn, app, code: str, user: dict, state: dict) -> dict:
    require(any(p["id"] == user["id"] for p in state["players"]), "Кімнату не знайдено", 404)
    data = snapshot(state, user["id"], set(app.events.online.get(code, {})))
    # Keep a retired-only allowlist restrictive until the host saves new settings.
    data["settings"] = {
        **state["settings"],
        "models": [
            model_id for model_id in state["settings"]["models"] if model_id in app.gateway.models
        ],
    }
    data["translation"] = bool(app.settings.deepl_free_key.get_secret_value())
    rules = await policy(conn)
    data["models"] = [
        m
        for m in await catalog(conn, app, rules)
        if not state["settings"]["models"] or m["id"] in state["settings"]["models"]
    ]
    if data.get("game") and state["phase"] in IMAGE_PHASES:
        data["job"] = await one(
            conn,
            """SELECT id,state,error FROM jobs
            WHERE room=? AND game=? AND stage=? AND user_id=? ORDER BY created DESC LIMIT 1""",
            (code, data["game"], data["stage"], user["id"]),
        )
        data["job"] = dict(data["job"]) if data["job"] else None
    return {"code": code, **data}


@router.post("/api/rooms", status_code=201)
async def create_room(request: Request, settings: RoomSettings):
    app = request.app.state
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        app.throttle.hit("create", user["id"], 5, 60)
        row = await one(conn, "SELECT count(*) AS total FROM rooms")
        rules = await policy(conn)
        require(row["total"] < rules["rooms"], "Забагато активних кімнат", 429)
        require(not set(settings.models) - app.gateway.models.keys(), "Невідома модель", 422)
        while True:
            code = "".join(secrets.choice(ALPHABET) for _ in range(7))
            if not await one(conn, "SELECT 1 FROM rooms WHERE code=?", (code,)):
                break
        await save_room(conn, code, new_room(user, settings))
    app.events.notify()
    return {"code": code}


@router.post("/api/rooms/{code}/join")
async def join(request: Request, code: str):
    app = request.app.state
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        app.throttle.hit("join", user["id"], 12, 60)
        app.throttle.hit("join-ip", request.client.host if request.client else "", 50, 60)
        code = room_code(code)
        room = await load_room(conn, code)
        if not any(p["id"] == user["id"] for p in room["players"]):
            require(user["id"] not in room["banned"], "Доступ до кімнати обмежено", 403)
            returning = room["game"] and any(p["id"] == user["id"] for p in room["game"]["players"])
            require(room["phase"] == "lobby" or returning, "Гра вже почалася")
            require(len(room["players"]) < room["settings"]["capacity"], "Кімната заповнена")
            room["players"].append(member(user))
            await save_room(conn, code, room)
    app.events.notify()
    return {"code": code}


@router.get("/api/rooms/{code}")
async def get_room(request: Request, code: str):
    app = request.app.state
    code = room_code(code)
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        return await view(conn, app, code, user, await load_room(conn, code))


async def lobby_action(conn, app, code: str, room: dict, uid: str, action: Action) -> bool:
    phase = room["phase"]
    kind = action.kind
    player = next(p for p in room["players"] if p["id"] == uid)
    host = room["host"] == uid
    if kind == "rename":
        require(phase == "lobby", "Нік у кімнаті можна змінити лише перед початком гри")
        require(1 <= len(action.value) <= 32, "Нік має містити від 1 до 32 символів", 422)
        player.update(
            nickname=action.value,
            avatar=action.avatar if action.avatar is not None else player["avatar"],
        )
    elif kind in {"leave", "kick"}:
        target = uid if kind == "leave" else action.value
        require(kind != "kick" or (host and target != uid), "Дія доступна хосту", 403)
        require(any(p["id"] == target for p in room["players"]), "Гравця не знайдено", 404)
        room["players"] = [p for p in room["players"] if p["id"] != target]
        if kind == "kick":
            require(len(room["banned"]) < 200, "Забагато видалених учасників")
            room["banned"].append(target)
        if not room["players"]:
            await conn.execute("DELETE FROM rooms WHERE code=?", (code,))
            return False
        if room["host"] == target:
            room["host"] = room["players"][0]["id"]
        if room["game"] and target in room["game"]["turns"]:
            room["game"]["turns"][target]["done"] = True
    elif kind == "host":
        require(host, "Дія доступна хосту", 403)
        require(any(p["id"] == action.value for p in room["players"]), "Гравця не знайдено", 404)
        room["host"] = action.value
    elif kind == "next":
        require(host and phase == "finished", "Гра ще триває")
        room.update(phase="lobby", game=None)
        for p in room["players"]:
            p["ready"] = False
    elif kind in {"ready", "configure", "start"}:
        require(phase == "lobby", "Гра вже почалася")
        if kind == "ready":
            player["ready"] = not player["ready"]
        elif kind == "configure":
            require(host, "Дія доступна хосту", 403)
            require(
                action.settings is not None and action.settings.capacity >= len(room["players"]),
                "Некоректні налаштування",
                422,
            )
            require(not set(action.settings.models) - app.gateway.models.keys(), "Невідома модель", 422)
            room["settings"] = action.settings.model_dump()
        else:
            require(host, "Дія доступна хосту", 403)
            rules = await policy(conn)
            settings = room["settings"]
            models = [
                m
                for m in app.gateway.models.values()
                if availability(app, m, rules) in {"available", "cold"}
                and (not settings["models"] or m.id in settings["models"])
            ]
            require(
                any(m.editing for m in models)
                if settings["mode"] in {"evolution", "chaos"}
                else bool(models),
                "Для цього режиму зараз немає доступної моделі",
            )
            for p in room["players"]:
                row = await one(conn, "SELECT status FROM users WHERE id=?", (p["id"],))
                require(row["status"] == "approved", "Видаліть учасника з відкликаним доступом")
            start(room, time.time(), countdown=app.settings.start_countdown)
    return True


async def play(conn, app, code: str, room: dict, uid: str, action: Action) -> tuple | None:
    game = room["game"]
    phase = room["phase"]
    require(
        game is not None
        and game["id"] == action.game
        and game["stage"] == action.stage
        and uid in game["turns"],
        "Завдання вже змінилося",
    )
    kind = action.kind
    if phase == "revealing":
        if kind == "reveal":
            require(room["host"] == uid, "Показом керує хост", 403)
            require(room["version"] == action.version, "Показ уже змінився")
            await reveal(
                conn,
                code,
                room,
                action.value,
                time.time(),
                auto=action.album_auto,
                reverse=action.album_reverse,
            )
        elif kind == "react":
            require(
                action.value in visible_images(room, uid),
                "Результат недоступний",
                404,
            )
            voters = game["reactions"].setdefault(action.value, [])
            if uid in voters:
                voters.remove(uid)
            else:
                voters.append(uid)
        else:
            raise HTTPException(409, "Гра перейшла до показу")
        return None
    require(phase in ACTIVE_PHASES and room["deadline"] > time.time(), "Час раунду вичерпано")
    turn = game["turns"][uid]
    if kind == "resume":
        require(turn["done"] and phase != "voting", "Цей хід ще не можна змінити")
        turn["done"] = False
        return None
    require(not turn["done"], "Завдання вже завершено")
    if kind == "text":
        require(phase in TEXT_PHASES and bool(action.value), "Введіть фразу", 422)
        turn.update(text=action.value, done=True)
    elif kind == "generate":
        require(phase in IMAGE_PHASES, "Генерація недоступна в цьому раунді")
        source = previous(game, uid, True).get("image") if phase == "editing" else None
        require(
            not action.translate or bool(app.settings.deepl_free_key.get_secret_value()),
            "Переклад не налаштовано",
            422,
        )
        app.throttle.hit("generate", uid, 10, 60)
        job = await reserve(conn, app, code, room, uid, action.model, action.value)
        return job, action.value, source, room["deadline"], action.translate
    elif kind in {"select", "confirm"}:
        require(phase in IMAGE_PHASES, "Вибір недоступний")
        require(any(v["id"] == action.value for v in turn["variants"]), "Варіант недоступний", 404)
        turn.update(selected=action.value, done=kind == "confirm")
    elif kind == "vote":
        require(
            phase == "voting" and any(o["image"] == action.value for o in options(game, uid)),
            "Варіант недоступний",
            404,
        )
        game["votes"][uid] = action.value
        turn["done"] = True
    else:
        raise HTTPException(409, "Дія недоступна")
    return None


@router.post("/api/rooms/{code}/action")
async def act(request: Request, code: str, action: Action):
    app = request.app.state
    code = room_code(code)
    task = None
    async with app.db.transaction() as conn:
        user = await identity(conn, request.cookies.get(SESSION), "approved")
        uid = user["id"]
        app.throttle.hit("action", uid, 60, 60)
        room = await load_room(conn, code)
        require(any(p["id"] == uid for p in room["players"]), "Кімнату не знайдено", 404)
        if action.kind in {"ready", "configure", "leave", "kick", "host", "start", "rename", "next"}:
            keep = await lobby_action(conn, app, code, room, uid, action)
            if not keep:
                app.events.notify()
                return {"ok": True}
        else:
            task = await play(conn, app, code, room, uid, action)
        await advance(conn, code, room, time.time())
        await save_room(conn, code, room)
    if task:
        running = asyncio.create_task(perform(app, *task), name=f"job:{task[0]}")
        app.jobs.add(running)
        running.add_done_callback(app.job_done)
    app.events.notify()
    return {"ok": True}


@router.websocket("/ws/{code}")
async def socket(ws: WebSocket, code: str):
    app = ws.app.state
    if ws.headers.get("origin") != app.settings.origin:
        await ws.close(1008)
        return
    raw = ws.cookies.get(SESSION)
    try:
        code = room_code(code)
        async with app.db.transaction() as conn:
            user = await identity(conn, raw, "approved")
            await view(conn, app, code, user, await load_room(conn, code))
        app.throttle.hit("ws", user["id"], 20, 60)
    except HTTPException:
        await ws.close(1008)
        return
    await ws.accept()
    uid = user["id"]
    if app.events.online.get(code, {}).get(uid, 0) >= 4:
        await ws.close(1008)
        return
    app.events.connect(code, uid)
    receive = asyncio.create_task(ws.receive_text())
    changed = None
    try:
        while True:
            event = app.events.changed
            async with app.db.transaction() as conn:
                user = await identity(conn, raw, "approved")
                data = await view(conn, app, code, user, await load_room(conn, code))
            async with asyncio.timeout(4):
                await ws.send_json(data)
            changed = asyncio.create_task(event.wait())
            done, _ = await asyncio.wait(
                (receive, changed), timeout=25, return_when=asyncio.FIRST_COMPLETED
            )
            changed.cancel()
            if receive in done:
                text = receive.result()
                app.throttle.hit("ws-message", uid, 10, 30)
                if text != "ping":
                    await ws.close(1008)
                    return
                receive = asyncio.create_task(ws.receive_text())
    except (HTTPException, ValidationError, TimeoutError, KeyError):
        await ws.close(1008)
    except (WebSocketDisconnect, OSError):
        return
    finally:
        receive.cancel()
        if changed:
            changed.cancel()
        await asyncio.gather(receive, *([changed] if changed else []), return_exceptions=True)
        app.events.disconnect(code, uid)


async def tick(app) -> None:
    offline: dict[str, tuple[str, float]] = {}
    while True:
        await asyncio.sleep(1)
        now = time.time()
        notify = False
        async with app.db.transaction() as conn:
            rows = await many(conn, "SELECT code,state,updated FROM rooms")
            for row in rows:
                code = row["code"]
                room = json.loads(row["state"])
                online = app.events.online.get(code, {})
                changed = False
                if not online and row["updated"] < now - 86400:
                    if room["phase"] == "revealing":
                        await reveal(conn, code, room, "finish", now)
                    await conn.execute("DELETE FROM rooms WHERE code=?", (code,))
                    offline.pop(code, None)
                    continue
                if online and room["host"] not in online:
                    host, since = offline.setdefault(code, (room["host"], now))
                    if host != room["host"]:
                        offline[code] = (room["host"], now)
                    elif now - since >= 30:
                        elected = next((p["id"] for p in room["players"] if p["id"] in online), None)
                        if elected:
                            room["host"] = elected
                            changed = True
                            offline.pop(code, None)
                else:
                    offline.pop(code, None)
                if room["deadline"] is not None and room["deadline"] <= now:
                    await advance(conn, code, room, now)
                    changed = True
                if changed:
                    await save_room(conn, code, room)
                    notify = True
            for provider, (_, until) in list(app.cooldown.items()):
                if until <= now:
                    del app.cooldown[provider]
                    notify = True
        if notify:
            app.events.notify()
