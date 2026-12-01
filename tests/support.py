import asyncio
from io import BytesIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from PIL import Image

from app.auth import issue_session
from app.config import Settings
from app.gateway import Generated, GenerationError
from app.main import create_app

ORIGIN = "http://127.0.0.1:5173"


def migrate(path: Path):
    import os

    name = "AI_PHONE_DATA"
    old = os.environ.get(name)
    os.environ[name] = str(path)
    try:
        command.upgrade(Config("alembic.ini"), "head")
    finally:
        if old is None:
            del os.environ[name]
        else:
            os.environ[name] = old


def test_app(path: Path, origin: str = ORIGIN, *, start_countdown: int = 0):
    migrate(path)
    return create_app(
        Settings(
            start_countdown=start_countdown,
            _env_file=None,
            origin=origin,
            data=path,
            telegram_client_id="123",
            telegram_secret="unit-test-only",
        )
    )


async def seed(app, players: int):
    async with app.state.db.transaction() as db:
        for i in range(players):
            uid = f"player-{i}"
            await db.execute(
                "INSERT INTO users(id,nickname,status,role) VALUES (?,?,?,?)",
                (
                    uid,
                    f"Гравець {i}",
                    "pending" if i == 1 else "approved",
                    "admin" if i == 0 else "player",
                ),
            )
        return [await issue_session(db, f"player-{i}") for i in range(players)]


def mock_gateway(app, delay: float = 0):
    import os

    image = BytesIO()
    if os.getenv("AI_PHONE_CAPTURE") == "1":
        source = Path(__file__).resolve().parents[1] / "frontend/src/assets/party-phone.webp"
        with Image.open(source) as artwork:
            frame = Image.new("RGB", (600, 600), "#a998e3")
            artwork.thumbnail((552, 552))
            frame.paste(artwork, ((600 - artwork.width) // 2, (600 - artwork.height) // 2), artwork)
            frame.save(image, "PNG")
    else:
        Image.new("RGB", (32, 32), "#a4d475").save(image, "PNG")
    encoded = image.getvalue()
    app.state.gateway.configured = lambda model: model.provider == "cloudflare"
    app.state.gateway.cost = lambda model, rules: 0

    async def generate(model, prompt, source=None):
        await asyncio.sleep(delay)
        if prompt == "timeout":
            raise GenerationError("timeout")
        if prompt == "limit":
            raise GenerationError("rate_limited")
        if model.id == "klein" and source is not None:
            assert source.startswith(b"RIFF")
        return Generated(encoded)

    app.state.gateway.generate = generate
