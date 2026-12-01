import asyncio
import json
import logging
import secrets
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import admin, auth, library, rooms
from app.config import Settings
from app.db import Database, one
from app.gateway import Gateway
from app.realtime import Events, Throttle

log = logging.getLogger("ai_phone")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state = app.state
        state.images = settings.data / "images"
        state.images.mkdir(parents=True, exist_ok=True, mode=0o700)
        state.db = Database(settings.data / "game.sqlite3")
        await state.db.open()
        state.events = Events()
        state.throttle = Throttle()
        state.jobs = set()
        state.cooldown = {}
        state.failures = {}
        state.model_stats = (0, {})
        state.ready = True

        def done(task: asyncio.Task) -> None:
            state.jobs.discard(task)
            if not task.cancelled() and task.exception():
                log.error(
                    json.dumps(
                        {
                            "event": "background_error",
                            "task": task.get_name(),
                            "type": type(task.exception()).__name__,
                        }
                    )
                )
                if task.get_name().startswith("service:"):
                    state.ready = False

        state.job_done = done
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20, read=150),
            trust_env=False,
            limits=httpx.Limits(max_connections=24, max_keepalive_connections=12),
            follow_redirects=False,
        ) as client:
            state.http = client
            state.gateway = Gateway(settings, client)
            async with state.db.transaction() as conn:
                await conn.execute("""UPDATE jobs SET state='failed',error='restarted'
                                      WHERE state IN ('running','queued')""")
                await conn.execute(
                    "UPDATE users SET role='player' WHERE role='admin' AND telegram_id<>?",
                    (settings.admin_telegram_id,),
                )
            services = [
                asyncio.create_task(fn(state), name=f"service:{fn.__name__}")
                for fn in (rooms.tick, library.clean)
            ]
            for task in services:
                task.add_done_callback(done)
            try:
                yield
            finally:
                tasks = services + list(state.jobs)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await state.db.connection.close()

    app = FastAPI(
        title=settings.name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.settings = settings
    app.state.secure = settings.origin.startswith("https://")

    @app.middleware("http")
    async def security(request: Request, call_next):
        request_id = secrets.token_hex(8)
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.headers.get("origin") != settings.origin
        ):
            response = JSONResponse({"detail": "Некоректне джерело запиту"}, 403)
        elif request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            body = bytearray()
            async for part in request.stream():
                body.extend(part)
                if len(body) > 16384:
                    break
            if len(body) > 16384:
                response = JSONResponse({"detail": "Запит завеликий"}, 413)
            else:
                request._body = bytes(body)
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if settings.production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": "Перевірте значення полів"}, 422)

    @app.get("/api/info")
    async def info():
        return {
            "name": settings.name,
            "login": bool(settings.telegram_client_id and settings.telegram_secret.get_secret_value()),
        }

    @app.get("/health/live")
    async def live():
        return {"ok": True}

    @app.get("/health/ready")
    async def ready():
        async with app.state.db.transaction() as conn:
            row = await one(conn, "SELECT 1")
        return JSONResponse(
            {"ok": bool(row and app.state.ready)}, 200 if row and app.state.ready else 503
        )

    for router in (auth.router, rooms.router, library.router, admin.router):
        app.include_router(router)
    return app


app = create_app()
