"""Loopback-only application used by Playwright and the load test."""

import os
from contextlib import asynccontextmanager
from tempfile import TemporaryDirectory

import uvicorn

from tests.support import mock_gateway, seed, test_app


def main():
    port = int(os.getenv("AI_PHONE_TEST_PORT", "8765"))
    origin = os.getenv("AI_PHONE_TEST_ORIGIN", "http://127.0.0.1:5173")
    with TemporaryDirectory(prefix="ai-phone-test-") as directory:
        from pathlib import Path

        app = test_app(Path(directory), origin, start_countdown=3)
        lifespan = app.router.lifespan_context
        tokens: list[str] = []

        @asynccontextmanager
        async def fixture(application):
            async with lifespan(application):
                tokens.extend(await seed(application, 105))
                mock_gateway(application, 0.15)
                async with application.state.db.transaction() as conn:
                    await conn.execute("UPDATE users SET status='approved' WHERE id='player-1'")
                yield

        app.router.lifespan_context = fixture

        @app.get("/api/test-fixture")
        async def fixtures():
            return {"tokens": tokens}

        uvicorn.run(app, host="127.0.0.1", port=port, ws_max_size=4096, access_log=False)


if __name__ == "__main__":
    main()
