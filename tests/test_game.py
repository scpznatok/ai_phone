import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import rooms
from app.auth import SESSION
from app.game import RoomSettings, advance, chain_index, phase_plan, reveal, start, visible_images
from tests.support import ORIGIN, mock_gateway, seed
from tests.support import test_app as create_test_app


@pytest.fixture
def scenario(tmp_path):
    app = create_test_app(tmp_path)
    with TestClient(app) as client:
        tokens = client.portal.call(seed, app, 6)
        mock_gateway(app, 0.10)

        def call(player, method, path, data=None, origin=ORIGIN):
            return client.request(
                method,
                path,
                json=data,
                headers={
                    "Origin": origin,
                    "Cookie": f"{SESSION}={tokens[player]}",
                },
            )

        yield app, client, call, tokens


def setup_room(call, **settings):
    code = call(0, "POST", "/api/rooms", settings).json()["code"]
    url = f"/api/rooms/{code}"
    assert call(0, "PATCH", "/api/admin/users/player-1", {"status": "approved"}).status_code == 200
    return code, url


def action(call, player, room, kind, **fields):
    state = call(player, "GET", room).json()
    return call(
        player,
        "POST",
        room + "/action",
        {
            "kind": kind,
            "game": state.get("game"),
            "stage": state.get("stage"),
            "version": state["version"],
            **fields,
        },
    )


def join_and_start(call, url, players=5):
    for i in range(1, players):
        assert call(i, "POST", url + "/join").status_code == 200
        assert action(call, i, url, "ready").status_code == 200
    assert action(call, 0, url, "start").status_code == 200


def await_jobs(app, client):
    async def wait():
        for _ in range(80):
            if not app.state.jobs:
                return
            await asyncio.sleep(0.025)
        raise AssertionError("generation jobs did not finish")

    client.portal.call(wait)


@pytest.mark.parametrize("n", [3, 5, 20, 50])
def test_ring(n):
    players = [{"id": str(i), "ready": True} for i in range(n)]
    state = {"players": players, "host": "0", "settings": RoomSettings(stages=50).model_dump()}
    start(state, 100)
    game = state["game"]
    for player in players:
        visited = set()
        for stage in range(n):
            game["stage"] = stage
            visited.add(chain_index(game, player["id"]))
        assert len(visited) == n


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("classic", ["writing", "generating", "describing"]),
        ("classic-image", ["generating", "guessing", "generating"]),
        ("evolution", ["generating", "editing", "editing"]),
        ("chaos", ["generating", "editing", "editing"]),
        ("same", ["generating"]),
        ("guess", ["writing", "generating", "guessing"]),
        ("battle", ["generating", "voting"]),
    ],
)
def test_mode_plan(mode, expected):
    assert phase_plan(RoomSettings(mode=mode).model_dump(), 3) == expected


def test_classic_end_to_end(scenario):
    app, client, call, _ = scenario
    assert call(1, "POST", "/api/rooms", {}).status_code == 403
    _, url = setup_room(call, stages=3, attempts=3)
    assert call(0, "GET", "/api/me").json()["can_rename"] is True
    assert call(0, "PATCH", "/api/me", {"nickname": "Профільний нік", "avatar": 8}).status_code == 200
    assert action(call, 0, url, "rename", value="Нік у лобі", avatar=9).status_code == 200
    join_and_start(call, url)
    assert call(0, "GET", "/api/me").json()["can_rename"] is False
    assert call(0, "PATCH", "/api/me", {"nickname": "Інший нік", "avatar": 8}).status_code == 409
    assert call(0, "PATCH", "/api/me", {"nickname": "Профільний нік", "avatar": 9}).status_code == 200
    assert action(call, 0, url, "rename", value="Інший нік").status_code == 409
    assert call(5, "GET", "/api/me").json()["can_rename"] is True
    first_player = call(0, "GET", url).json()["players"][0]
    assert (first_player["nickname"], first_player["avatar"]) == ("Нік у лобі", 9)
    for i in range(5):
        assert action(call, i, url, "text", value=f"private-{i}").status_code == 200
    for i in range(5):
        view = call(i, "GET", url).json()
        assert view["prompt"] == f"private-{(i - 1) % 5}"
        assert view["attempts_left"] == 3
        assert "chains" not in view and f"private-{i}" not in str(view)
    assert call(5, "GET", url).status_code == 404
    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(
            pool.map(
                lambda i: action(call, i, url, "generate", model="schnell", value=f"drawing-{i}"),
                range(5),
            )
        )
    assert [r.status_code for r in responses] == [200] * 5
    await_jobs(app, client)
    first = call(0, "GET", url).json()["turn"]["variants"][0]["id"]
    assert call(2, "GET", f"/api/images/{first}").status_code == 404
    assert call(0, "GET", f"/api/images/{first}").content.startswith(b"RIFF")
    assert action(call, 0, url, "generate", model="klein", value="second try").status_code == 200
    await_jobs(app, client)
    view = call(0, "GET", url).json()
    variants = view["turn"]["variants"]
    assert len(variants) == 2 and variants[0]["id"] == first
    assert view["attempts_left"] == 1
    assert action(call, 0, url, "generate", model="klein", value="last try").status_code == 200
    await_jobs(app, client)
    assert call(0, "GET", url).json()["attempts_left"] == 0
    assert action(call, 0, url, "generate", model="klein", value="over limit").status_code == 429
    album_image = call(1, "GET", url).json()["turn"]["variants"][0]["id"]
    for i in range(5):
        state = call(i, "GET", url).json()
        result = state["turn"]["variants"][0]["id"]
        assert action(call, i, url, "confirm", value=result).status_code == 200
    assert call(1, "GET", url).json()["input_image"] == first
    assert "drawing-0" not in call(1, "GET", url).text
    assert call(2, "GET", f"/api/images/{first}").status_code == 404
    for i in range(5):
        assert action(call, i, url, "text", value=f"description-{i}").status_code == 200
    assert call(0, "GET", url).json()["phase"] == "revealing"
    assert call(0, "GET", f"/api/images/{first}").status_code == 404
    game = call(0, "GET", url).json()["game"]
    assert call(0, "GET", f"/api/history/{game}").status_code == 404
    assert all(not chain for chain in call(1, "GET", url).json()["chains"])
    assert action(call, 1, url, "reveal", value="+").status_code == 403
    assert action(call, 0, url, "reveal", value="+").status_code == 200
    assert len(call(1, "GET", url).json()["chains"][0]) == 1
    assert call(1, "GET", f"/api/images/{album_image}").status_code == 404
    assert action(call, 1, url, "react", value=album_image).status_code == 404
    assert action(call, 0, url, "reveal", value="+").status_code == 200
    assert len(call(1, "GET", url).json()["chains"][0]) == 2
    assert call(1, "GET", f"/api/images/{album_image}").status_code == 200
    assert action(call, 1, url, "react", value=album_image).status_code == 200
    for _ in range(13):
        assert action(call, 0, url, "reveal", value="+").status_code == 200
    assert call(0, "GET", url).json()["phase"] == "revealing"
    assert action(call, 0, url, "reveal", value="+").status_code == 200
    history = call(0, "GET", f"/api/history/{game}").json()
    assert call(0, "PATCH", "/api/me", {"nickname": "Після гри", "avatar": 9}).status_code == 200
    assert history["players"][0]["nickname"] == "Нік у лобі"
    assert history["chains"][4][1]["image"] == first
    assert call(0, "PUT", f"/api/favorites/{first}?saved=true").status_code == 200
    assert call(5, "GET", f"/api/history/{game}").status_code == 404
    assert call(5, "GET", f"/api/images/{first}").status_code == 404
    assert call(1, "GET", f"/api/images/{first}").status_code == 200
    assert action(call, 0, url, "next").status_code == 200
    assert call(1, "GET", f"/api/images/{first}").status_code == 200


def test_image_first_passes_only_the_previous_players_image_or_guess(scenario):
    app, client, call, _ = scenario
    _, url = setup_room(call, mode="classic-image", stages=4, topic="Попередня тема")
    join_and_start(call, url, players=4)

    def generate_images(prompts):
        for player, prompt in enumerate(prompts):
            assert action(call, player, url, "generate", model="klein", value=prompt).status_code == 200
        await_jobs(app, client)
        images = [call(player, "GET", url).json()["turn"]["variants"][0]["id"] for player in range(4)]
        for player, image in enumerate(images):
            assert action(call, player, url, "confirm", value=image).status_code == 200
        return images

    initial = call(0, "GET", url).json()
    assert initial["phase"] == "generating" and initial["prompt"] == ""
    assert initial["stage"] == 0 and initial["total"] == 4
    assert action(call, 0, url, "text", value="Пропустити генерацію").status_code == 422
    prompts = [f"Початковий промпт {player}" for player in range(4)]
    first_images = generate_images(prompts)
    guesses = [f"Здогадка {player}" for player in range(4)]
    for player, guess in enumerate(guesses):
        view = call(player, "GET", url).json()
        assert view["phase"] == "guessing" and "prompt" not in view
        assert view["input_image"] == first_images[(player - 1) % 4]
        assert prompts[(player - 1) % 4] not in str(view)
        assert call(player, "GET", f"/api/images/{first_images[(player + 1) % 4]}").status_code == 404
        assert action(call, player, url, "text", value=guess).status_code == 200
    for player in range(4):
        view = call(player, "GET", url).json()
        assert view["phase"] == "generating" and view["prompt"] == guesses[(player - 1) % 4]
        assert "input_image" not in view
    regenerated = generate_images([guesses[(player - 1) % 4] for player in range(4)])
    for player in range(4):
        view = call(player, "GET", url).json()
        assert view["phase"] == "guessing"
        assert view["input_image"] == regenerated[(player - 1) % 4]
        assert action(call, player, url, "text", value=f"Фінальна здогадка {player}").status_code == 200
    assert call(0, "GET", url).json()["phase"] == "revealing"


def test_timeouts_limits_and_disable(scenario):
    app, client, call, _ = scenario
    _, url = setup_room(call, mode="same", topic="Test")
    join_and_start(call, url, 2)
    assert action(call, 0, url, "generate", model="klein", value="timeout").status_code == 200
    await_jobs(app, client)
    failed = call(0, "GET", url).json()
    assert failed["job"]["error"] == "timeout"
    assert failed["attempts_left"] == 3
    assert action(call, 0, url, "generate", model="schnell", value="limit").status_code == 200
    await_jobs(app, client)
    assert call(0, "GET", url).json()["job"]["error"] == "rate_limited"
    assert action(call, 1, url, "generate", model="schnell", value="test").status_code == 429
    app.state.cooldown.clear()
    assert call(0, "PUT", "/api/admin/limits", {"disabled": ["klein"], "daily": 3}).status_code == 200
    assert action(call, 1, url, "generate", model="klein", value="test").status_code == 429
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda i: action(call, i, url, "generate", model="schnell", value="test"), (0, 1))
        )
    assert sorted(result.status_code for result in results) == [200, 429]
    await_jobs(app, client)


def test_retired_models_are_removed_from_catalog_and_saved_settings_remain_editable(scenario):
    app, client, call, _ = scenario
    code, url = setup_room(call)

    async def seed_retired_models():
        async with app.state.db.transaction() as conn:
            state = await rooms.load_room(conn, code)
            state["settings"]["models"] = ["ms-qwen", "horde", "klein"]
            await rooms.save_room(conn, code, state)
            await conn.execute(
                "INSERT INTO settings VALUES ('generation',?)",
                (
                    json.dumps(
                        {
                            "default": "ms-qwen",
                            "disabled": ["horde"],
                            "providers": ["horde"],
                            "estimates": {"ms-qwen": 0},
                            "display": {"horde": {"name": "Stable Diffusion"}},
                        }
                    ),
                ),
            )

    client.portal.call(seed_retired_models)
    retired = {"ms-qwen", "horde"}
    admin = call(0, "GET", "/api/admin").json()
    assert len(admin["models"]) == 7
    assert retired.isdisjoint(model["id"] for model in admin["models"])
    limits = admin["limits"]
    assert limits["default"] == "z-image"
    assert not any(limits[key] for key in ("disabled", "providers", "estimates", "display"))
    assert call(0, "PUT", "/api/admin/limits", limits).status_code == 200
    assert (
        call(
            0, "POST", "/api/admin/test", {"model": "horde", "prompt": "test", "confirmed": True}
        ).status_code
        == 422
    )
    room = call(0, "GET", url).json()
    assert room["settings"]["models"] == ["klein"]
    assert [model["id"] for model in room["models"]] == ["klein"]
    assert action(call, 0, url, "configure", settings=room["settings"]).status_code == 200


def test_socket_csrf_revocation_and_reconnect(scenario):
    _, client, call, tokens = scenario
    code, url = setup_room(call)
    assert call(1, "POST", url + "/join").status_code == 200
    assert (
        call(1, "POST", url + "/action", {"kind": "ready"}, origin="https://other.test").status_code
        == 403
    )
    headers = {"Origin": ORIGIN, "Cookie": f"{SESSION}={tokens[1]}"}
    with client.websocket_connect(f"/ws/{code}", headers=headers) as ws:
        assert ws.receive_json()["phase"] == "lobby"
        ws.send_text("invalid")
        with pytest.raises(Exception) as exc:
            ws.receive_json()
        assert getattr(exc.value, "code", None) == 1008
    with client.websocket_connect(f"/ws/{code}", headers=headers) as ws:
        assert ws.receive_json()["phase"] == "lobby"
        assert call(0, "PATCH", "/api/admin/users/player-1", {"status": "suspended"}).status_code == 200
        with pytest.raises(Exception) as exc:
            ws.receive_json()
        assert getattr(exc.value, "code", None) == 1008
    assert call(1, "GET", url).status_code == 401
    assert call(5, "GET", "/api/images/" + ("a" * 32)).status_code == 404


def test_stale_vote_and_host_leave(scenario):
    app, client, call, _ = scenario
    _, url = setup_room(call, mode="battle", topic="Test")
    join_and_start(call, url, 3)
    for i in range(3):
        assert action(call, i, url, "generate", model="schnell", value=str(i)).status_code == 200
    await_jobs(app, client)
    for i in range(3):
        result = call(i, "GET", url).json()["turn"]["variants"][0]["id"]
        assert action(call, i, url, "confirm", value=result).status_code == 200
    target = call(0, "GET", url).json()["options"][0]["image"]
    assert action(call, 0, url, "vote", value=target).status_code == 200
    assert action(call, 0, url, "vote", value=target).status_code == 409
    assert action(call, 0, url, "leave").status_code == 200
    assert call(1, "GET", url).json()["host"] == "player-1"
    assert call(0, "GET", url).status_code == 404
    assert call(3, "POST", url + "/join").status_code == 409
    assert call(0, "POST", url + "/join").status_code == 200
    assert call(0, "GET", url).json()["host"] == "player-1"


def test_host_disconnect_transfers_after_grace(scenario, monkeypatch):
    app, client, call, tokens = scenario
    code, url = setup_room(call)
    assert call(1, "POST", url + "/join").status_code == 200
    host_headers = {"Origin": ORIGIN, "Cookie": f"{SESSION}={tokens[0]}"}
    guest_headers = {"Origin": ORIGIN, "Cookie": f"{SESSION}={tokens[1]}"}
    with client.websocket_connect(f"/ws/{code}", headers=guest_headers) as guest:
        assert guest.receive_json()["host"] == "player-0"
        with client.websocket_connect(f"/ws/{code}", headers=host_headers) as host:
            assert host.receive_json()["host"] == "player-0"
        now = time.time()
        ticks = count()
        monkeypatch.setattr(rooms, "time", SimpleNamespace(time=lambda: now + 31 * next(ticks)))

        async def wait_for_transfer():
            async with asyncio.timeout(5):
                for _ in range(30):
                    async with app.state.db.transaction() as conn:
                        if (await rooms.load_room(conn, code))["host"] == "player-1":
                            return
                    await asyncio.sleep(0.1)
                raise AssertionError("Host grace period expired without transfer")

        client.portal.call(wait_for_transfer)
        assert call(1, "GET", url).json()["host"] == "player-1"


def test_expired_session_and_payload_cap(scenario):
    app, client, call, _ = scenario

    async def expire():
        async with app.state.db.transaction() as db:
            await db.execute(
                "UPDATE sessions SET expires=? WHERE user_id='player-1'", (time.time() - 1,)
            )

    client.portal.call(expire)
    assert call(1, "GET", "/api/me").status_code == 401
    assert call(0, "POST", "/api/rooms", {"topic": "a" * 17000}).status_code == 413
    assert call(0, "POST", "/api/rooms", {"host": "player-1"}).status_code == 422


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (2, ["writing", "generating"]),
        (3, ["writing", "generating", "describing"]),
        (4, ["writing", "generating", "describing", "generating"]),
    ],
)
def test_classic_turns_match_player_count(count, expected):
    assert phase_plan(RoomSettings().model_dump(), count) == expected


async def test_countdown_does_not_consume_writing_time():
    players = [{"id": "first"}, {"id": "second"}]
    room = {"players": players, "host": "first", "settings": RoomSettings().model_dump()}
    start(room, 100, countdown=3)
    assert room["phase"] == "starting"
    assert room["game"]["turns"] == {}
    await advance(None, "TEST", room, 102)
    assert room["phase"] == "starting"
    await advance(None, "TEST", room, 103)
    assert room["phase"] == "writing"
    assert room["deadline"] == 148


async def test_reverse_autoplay_waits_between_albums():
    game = {
        "turns": {"p": {}},
        "reveal": 0,
        "reveal_step": 0,
        "auto": False,
        "chains": [[{"image": "first"}, {"image": "last"}], [{"image": "second-album"}]],
    }
    state = {"phase": "revealing", "game": game, "deadline": None}
    await reveal(None, "TEST", state, "begin", 100, auto=True, reverse=True)
    assert visible_images(state, "p") == {"last"}
    assert state["deadline"] == 108
    await advance(None, "TEST", state, 108)
    assert visible_images(state, "p") == {"first", "last"}
    assert state["deadline"] is None
    await advance(None, "TEST", state, 130)
    assert game["reveal"] == 0
    await reveal(None, "TEST", state, "+", 131)
    assert visible_images(state, "p") == {"first", "last", "second-album"}


def test_reveal_blocks_hidden_images():
    active = {
        "phase": "revealing",
        "game": {
            "turns": {"p": {}},
            "reveal": 0,
            "chains": [[{"image": "first"}], [{"image": "second"}]],
        },
    }
    assert visible_images(active, "p") == {"first"}
    active["game"]["reveal_step"] = 0
    assert visible_images(active, "p") == set()
    active["game"]["reveal_step"] = 1
    assert visible_images(active, "p") == {"first"}
