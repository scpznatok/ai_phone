import asyncio
import json
import logging
import secrets
import time

from app.db import many, one
from app.game import advance, attempts_left, require, save_room
from app.gateway import RETIRED_MODEL_IDS, GenerationError
from app.storage import normalize_image, store_image

log = logging.getLogger("ai_phone.generation")
DEFAULT_POLICY = {
    "daily": 350,
    "monthly": 6000,
    "user": 80,
    "room": 350,
    "model": 350,
    "provider": 350,
    "parallel": 8,
    "rooms": 40,
    "budget": 0,
    "retention": 30,
    "disabled": [],
    "providers": [],
    "estimates": {},
    "display": {},
    "default": "z-image",
}


async def policy(conn) -> dict:
    row = await one(conn, "SELECT value FROM settings WHERE key='generation'")
    rules = DEFAULT_POLICY | (json.loads(row["value"]) if row else {})
    rules["disabled"] = [model_id for model_id in rules["disabled"] if model_id not in RETIRED_MODEL_IDS]
    rules["providers"] = [provider for provider in rules["providers"] if provider != "horde"]
    for key in ("estimates", "display"):
        rules[key] = {
            model_id: value
            for model_id, value in rules[key].items()
            if model_id not in RETIRED_MODEL_IDS
        }
    if rules["default"] in RETIRED_MODEL_IDS:
        rules["default"] = DEFAULT_POLICY["default"]
    return rules


def availability(app, model, rules: dict) -> str:
    if model.id in rules["disabled"] or model.provider in rules["providers"]:
        return "disabled"
    if not app.gateway.configured(model):
        return "not_configured"
    if app.gateway.cost(model, rules) is None or app.gateway.cost(model, rules) > rules["budget"]:
        return "budget_required"
    status, until = app.cooldown.get(model.provider, ("available", 0))
    return status if time.time() < until else ("cold" if model.provider == "modal" else "available")


async def catalog(conn, app, rules: dict) -> list[dict]:
    stamp, stats = app.model_stats
    now = time.time()
    if now - stamp >= 5:
        rows = await many(
            conn,
            """WITH ranked AS (
                SELECT model, state, latency, inference_seconds,
                    row_number() OVER (PARTITION BY model ORDER BY created DESC) AS recent
                FROM jobs WHERE created>? AND state IN ('success','failed')
            ), samples AS (
                SELECT *, row_number() OVER (PARTITION BY model ORDER BY latency) AS position,
                    count(*) OVER (PARTITION BY model) AS total FROM ranked WHERE recent<=250
            )
            SELECT model,count(*) AS attempts,sum(state='success') AS successes,
                   avg(CASE WHEN state='success' THEN latency END) AS seconds,
                   max(CASE WHEN position=(total+1)/2 THEN latency END) AS p50,
                   max(CASE WHEN position=(total*95+99)/100 THEN latency END) AS p95,
                   sum(inference_seconds) AS inference_seconds
            FROM samples GROUP BY model""",
            (now - 30 * 86400,),
        )
        stats = {row["model"]: row for row in rows}
        app.model_stats = now, stats
    result = [
        {
            **m.public(),
            **rules["display"].get(m.id, {}),
            "status": availability(app, m, rules),
            "preferred": m.id == rules["default"],
            "estimate": app.gateway.cost(m, rules),
            "stats": stats.get(m.id),
        }
        for m in app.gateway.models.values()
    ]
    return sorted(result, key=lambda m: m.get("order", 100))


async def reserve(
    conn, app, code: str, state: dict | None, user: str, model_id: str, prompt: str
) -> str:
    game = state["game"] if state else None
    model = app.gateway.models.get(model_id)
    rules = await policy(conn)
    require(bool(prompt), "Введіть промпт", 422)
    require(model is not None, "Невідома модель", 422)
    if state:
        require(
            not state["settings"]["models"] or model_id in state["settings"]["models"],
            "Модель недоступна в кімнаті",
        )
        require(state["phase"] != "editing" or model.editing, "Потрібна модель з редагуванням")
    require(availability(app, model, rules) in {"available", "cold"}, "Модель зараз недоступна", 429)
    now = time.time()
    active = await one(
        conn,
        """SELECT count(*) AS total, sum(user_id=?) AS mine
                               FROM jobs WHERE state IN ('queued','running')""",
        (user,),
    )
    require(
        active["total"] < rules["parallel"] and not active["mine"],
        "Генерація вже виконується або черга заповнена",
        429,
    )
    daily = int(now // 86400 * 86400)
    month = time.gmtime(now)
    from calendar import timegm

    monthly = timegm((month.tm_year, month.tm_mon, 1, 0, 0, 0))
    count = await one(
        conn,
        """SELECT count(*) AS monthly,
        coalesce(sum(created>=:day), 0) AS daily,
        coalesce(sum(created>=:day AND user_id=:user), 0) AS user,
        coalesce(sum(created>=:day AND room=:room), 0) AS room,
        coalesce(sum(created>=:day AND model=:model), 0) AS model,
        coalesce(sum(created>=:day AND provider=:provider), 0) AS provider,
        coalesce(sum(estimate), 0) AS spent FROM jobs WHERE created>=:month""",
        {
            "day": daily,
            "month": monthly,
            "user": user,
            "room": code,
            "model": model_id,
            "provider": model.provider,
        },
    )
    require(
        all(count[k] < rules[k] for k in ("monthly", "daily", "user", "room", "model", "provider")),
        "Ліміт генерацій вичерпано",
        429,
    )
    estimate = app.gateway.cost(model, rules)
    require(count["spent"] + estimate <= rules["budget"], "Місячний бюджет вичерпано", 429)
    if state:
        require(attempts_left(state, user) != 0, "Спроби вичерпано", 429)
    disk = await one(conn, "SELECT coalesce(sum(bytes),0) AS bytes FROM jobs")
    require(
        disk["bytes"] + (1 + active["total"]) * 6 * 1024**2 <= app.settings.disk_limit_mb * 1024**2,
        "Сховище заповнене",
        507,
    )
    job = secrets.token_hex(16)
    await conn.execute(
        """INSERT INTO jobs(id,room,game,stage,user_id,provider,model,created,state,estimate)
                          VALUES (?,?,?,?,?,?,?,?,'queued',?)""",
        (
            job,
            code,
            game["id"] if game else "",
            game["stage"] if game else 0,
            user,
            model.provider,
            model_id,
            now,
            estimate,
        ),
    )
    return job


async def perform(
    app, job_id: str, prompt: str, source: str | None, deadline: float, translate: bool
) -> None:
    async with app.db.transaction() as conn:
        job = await one(conn, "SELECT * FROM jobs WHERE id=? AND state='queued'", (job_id,))
        if not job:
            return
        model = app.gateway.models[job["model"]]
        rules = await policy(conn)
        user = await one(conn, "SELECT status FROM users WHERE id=?", (job["user_id"],))
        rejection = availability(app, model, rules)
        if not user or user["status"] != "approved" or deadline <= time.time():
            rejection = "expired"
        if rejection not in {"available", "cold"}:
            await conn.execute("UPDATE jobs SET state='failed',error=? WHERE id=?", (rejection, job_id))
            app.events.notify()
            return
        await conn.execute("UPDATE jobs SET state='running' WHERE id=?", (job_id,))
    started = time.monotonic()
    image = None
    error = None
    inference_seconds = None
    translated = None
    try:
        async with asyncio.timeout(min(180, max(0, deadline - time.time()))):
            original = (
                await asyncio.to_thread((app.images / f"{source}.webp").read_bytes) if source else None
            )
            if translate:
                translated = await app.gateway.translate(prompt)
            result = await app.gateway.generate(model, translated or prompt, original)
            inference_seconds = result.inference_seconds
            image = await asyncio.to_thread(normalize_image, result.content)
        await asyncio.to_thread(store_image, app.images, job_id, image)
    except GenerationError as exc:
        error = exc.code
    except TimeoutError:
        error = "timeout"
    except OSError:
        error = "storage_error"
    elapsed = time.monotonic() - started
    if not error or error in {"timeout", "provider_error", "rate_limited", "quota_exhausted"}:
        if error:
            failures = app.failures.get(model.provider, 0) + 1
            app.failures[model.provider] = failures
            if error in {"rate_limited", "quota_exhausted"} or failures >= 3:
                app.cooldown[model.provider] = (
                    error,
                    time.time() + (60 if error == "rate_limited" else 120),
                )
        else:
            app.failures.pop(model.provider, None)
            app.cooldown.pop(model.provider, None)
    async with app.db.transaction() as conn:
        row = await one(conn, "SELECT state FROM rooms WHERE code=?", (job["room"],))
        room = json.loads(row["state"]) if row else None
        game = room["game"] if room else None
        user = await one(conn, "SELECT status FROM users WHERE id=?", (job["user_id"],))
        rules = await policy(conn)
        turn = game["turns"].get(job["user_id"]) if game else None
        if not (
            room
            and room["phase"] in {"generating", "editing"}
            and game["id"] == job["game"]
            and game["stage"] == job["stage"]
            and room["deadline"] > time.time()
            and turn
            and not turn["done"]
            and user["status"] == "approved"
            and model.id not in rules["disabled"]
            and model.provider not in rules["providers"]
        ):
            error = error or "expired"
        await conn.execute(
            "UPDATE jobs SET state=?,latency=?,error=?,bytes=?,inference_seconds=? WHERE id=?",
            (
                "failed" if error else "success",
                elapsed,
                error,
                len(image) if image else 0,
                inference_seconds,
                job_id,
            ),
        )
        if not error:
            turn["variants"].append(
                {
                    "id": job_id,
                    "model": rules["display"].get(model.id, {}).get("name", model.name),
                    "prompt": prompt,
                    "translated": translated,
                }
            )
            await advance(conn, job["room"], room, time.time())
            await save_room(conn, job["room"], room)
    log.info(
        json.dumps(
            {
                "event": "generation",
                "job": job_id,
                "provider": model.provider,
                "model": model.id,
                "seconds": elapsed,
                "inference_seconds": inference_seconds,
                "error": error,
            }
        )
    )
    app.events.notify()
