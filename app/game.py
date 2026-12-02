import json
import secrets
import time
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.db import one

Mode = Literal["classic", "classic-image", "evolution", "chaos", "same", "guess", "battle"]
IMAGE_PHASES = {"generating", "editing"}
TEXT_PHASES = {"writing", "describing", "guessing"}
ACTIVE_PHASES = IMAGE_PHASES | TEXT_PHASES | {"voting"}
AVATAR_COUNT = 10


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RoomSettings(Input):
    mode: Mode = "classic"
    capacity: int = Field(20, ge=2, le=50)
    stages: int = Field(20, ge=2, le=50)
    attempts: Literal[0, 1, 3, 5] = 3
    write_seconds: int = Field(45, ge=15, le=300)
    image_seconds: int = Field(120, ge=30, le=600)
    vote_seconds: int = Field(30, ge=15, le=180)
    topic: str = Field("", max_length=500)
    models: list[str] = Field(default_factory=list, max_length=30)


class Action(Input):
    kind: Literal[
        "ready",
        "configure",
        "leave",
        "kick",
        "host",
        "start",
        "rename",
        "text",
        "generate",
        "select",
        "confirm",
        "resume",
        "vote",
        "reveal",
        "react",
        "next",
    ]
    game: str | None = Field(None, max_length=32)
    stage: int | None = Field(None, ge=0, le=50)
    version: int | None = Field(None, ge=0)
    value: str = Field("", max_length=1000)
    model: str = Field("", max_length=80)
    settings: RoomSettings | None = None
    avatar: int | None = Field(None, ge=0, lt=AVATAR_COUNT)
    translate: bool = False
    album_auto: bool = False
    album_reverse: bool = False


def require(condition: bool, detail: str, status: int = 409) -> None:
    if not condition:
        raise HTTPException(status, detail)


def member(user: dict) -> dict:
    return {"id": user["id"], "nickname": user["nickname"], "avatar": user["avatar"], "ready": False}


def new_room(host: dict, settings: RoomSettings) -> dict:
    return {
        "phase": "lobby",
        "version": 0,
        "host": host["id"],
        "players": [member(host)],
        "settings": settings.model_dump(),
        "deadline": None,
        "game": None,
        "banned": [],
    }


async def load_room(conn, code: str) -> dict:
    row = await one(conn, "SELECT state FROM rooms WHERE code=?", (code,))
    require(row is not None, "Кімнату не знайдено", 404)
    return json.loads(row["state"])


async def save_room(conn, code: str, state: dict) -> None:
    state["version"] += 1
    await conn.execute(
        """INSERT INTO rooms VALUES (?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET
                       phase=excluded.phase, deadline=excluded.deadline, updated=excluded.updated,
                       state=excluded.state""",
        (code, state["phase"], state["deadline"], time.time(), json.dumps(state)),
    )


def phase_plan(settings: dict, player_count: int) -> list[str]:
    mode = settings["mode"]
    size = min(settings["stages"], player_count)
    if mode == "classic":
        return ["writing"] + ["generating" if i % 2 else "describing" for i in range(1, size)]
    if mode == "classic-image":
        return ["guessing" if i % 2 else "generating" for i in range(size)]
    if mode in {"evolution", "chaos"}:
        return ["generating"] + ["editing"] * (size - 1)
    return {
        "same": ["generating"],
        "guess": ["writing", "generating", "guessing"],
        "battle": ["generating", "voting"],
    }[mode]


def start(state: dict, now: float, *, countdown: int = 0) -> None:
    players = state["players"]
    settings = state["settings"]
    require(len(players) >= (3 if settings["mode"] == "guess" else 2), "Замало гравців")
    require(settings["mode"] not in {"same", "battle"} or bool(settings["topic"]), "Вкажіть тему гри")
    state["game"] = {
        "id": secrets.token_hex(16),
        "players": [dict(p) for p in players],
        "plan": phase_plan(settings, len(players)),
        "stage": 0,
        "chains": [[] for _ in players],
        "turns": {},
        "votes": {},
        "reactions": {},
        "reveal": 0,
        "auto": False,
    }
    if countdown:
        state.update(phase="starting", deadline=now + countdown)
    else:
        open_stage(state, now)


def chain_index(game: dict, user_id: str) -> int:
    index = next(i for i, player in enumerate(game["players"]) if player["id"] == user_id)
    return (index - game["stage"]) % len(game["players"])


def open_stage(state: dict, now: float) -> None:
    game = state["game"]
    phase = game["plan"][game["stage"]]
    state["phase"] = phase
    key = (
        "image_seconds"
        if phase in IMAGE_PHASES
        else "vote_seconds"
        if phase == "voting"
        else "write_seconds"
    )
    state["deadline"] = now + state["settings"][key]
    remaining = {p["id"] for p in state["players"]}
    game["turns"] = {
        p["id"]: {"text": None, "selected": None, "variants": [], "done": p["id"] not in remaining}
        for p in game["players"]
    }
    if phase == "voting":
        for player in game["players"]:
            if not options(game, player["id"]):
                game["turns"][player["id"]]["done"] = True


def options(game: dict, user_id: str) -> list[dict]:
    return [
        {"image": step["image"], "model": step["model"]}
        for chain in game["chains"]
        for step in chain[-1:]
        if step["image"] and step["author"] != user_id
    ]


def previous(game: dict, user_id: str, recover_image: bool = False) -> dict:
    chain = game["chains"][chain_index(game, user_id)]
    if recover_image:
        return next((step for step in reversed(chain) if step["image"]), {})
    return chain[-1] if chain else {}


def attempts_left(state: dict, user_id: str) -> int | None:
    limit = state["settings"]["attempts"]
    if not limit:
        return None
    return max(0, limit - len(state["game"]["turns"][user_id]["variants"]))


def revealed_chains(game: dict) -> list[list[dict]]:
    current = game["reveal"]
    chains = game["chains"]
    ordered = [list(reversed(chain)) for chain in chains] if game.get("reveal_reverse") else chains
    return [
        chain if i < current else chain[: game.get("reveal_step", len(chain))] if i == current else []
        for i, chain in enumerate(ordered)
    ]


def visible_images(state: dict, user_id: str) -> set[str]:
    game = state["game"]
    if not game or user_id not in game["turns"]:
        return set()
    phase = state["phase"]
    if phase in {"revealing", "finished"}:
        chains = game["chains"] if phase == "finished" else revealed_chains(game)
        return {s["image"] for c in chains for s in c if s["image"]}
    if phase == "voting":
        return {o["image"] for o in options(game, user_id)}
    images = {v["id"] for v in game["turns"][user_id]["variants"]}
    if phase in {"editing", "describing", "guessing"}:
        image = previous(game, user_id, phase == "editing").get("image")
        if image:
            images.add(image)
    return images


def snapshot(state: dict, user_id: str, online: set[str]) -> dict:
    game = state["game"]
    phase = state["phase"]
    data = {k: state[k] for k in ("version", "phase", "host", "settings", "deadline")}
    data["players"] = [{**p, "online": p["id"] in online} for p in state["players"]]
    data["now"] = time.time()
    if not game or user_id not in game["turns"]:
        return data
    turn = game["turns"][user_id]
    data.update(
        game=game["id"],
        stage=game["stage"],
        total=len(game["plan"]),
        done=sum(t["done"] for t in game["turns"].values()),
    )
    if phase in {"revealing", "finished"}:
        data["reveal"] = game["reveal"]
        data["auto"] = game["auto"]
        data["reveal_players"] = game["players"]
        data["chains"] = game["chains"] if phase == "finished" else revealed_chains(game)
        data["album_size"] = len(game["chains"][game["reveal"]])
        shown = visible_images(state, user_id)
        data["reactions"] = {
            image: len(users) for image, users in game["reactions"].items() if image in shown
        }
        data["votes"] = {
            image: list(game["votes"].values()).count(image)
            for image in set(game["votes"].values())
            if image in shown
        }
    elif phase == "voting":
        data.update(options=options(game, user_id), turn={"done": turn["done"]})
    else:
        prior = previous(game, user_id, phase == "editing")
        data["turn"] = {k: turn[k] for k in ("done", "variants", "selected", "text")}
        if phase in IMAGE_PHASES:
            data["attempts_left"] = attempts_left(state, user_id)
        if phase == "generating":
            topic = "" if state["settings"]["mode"] == "classic-image" else state["settings"]["topic"]
            data["prompt"] = prior.get("text") or topic
        elif phase in {"editing", "describing", "guessing"}:
            data["input_image"] = prior.get("image")
    return data


async def advance(conn, code: str, state: dict, now: float) -> None:
    game = state["game"]
    phase = state["phase"]
    if phase == "starting":
        if state["deadline"] <= now:
            open_stage(state, now)
        return
    if phase in ACTIVE_PHASES:
        if state["deadline"] > now and not all(t["done"] for t in game["turns"].values()):
            return
        if phase != "voting":
            for user_id, turn in game["turns"].items():
                variants = turn["variants"]
                image = next(
                    (v for v in variants if v["id"] == turn["selected"]),
                    variants[-1] if variants else None,
                )
                game["chains"][chain_index(game, user_id)].append(
                    {
                        "author": user_id,
                        "text": image["prompt"] if image else turn["text"],
                        "translated": image.get("translated") if image else None,
                        "image": image["id"] if image else None,
                        "model": image["model"] if image else None,
                    }
                )
        if game["stage"] + 1 < len(game["plan"]):
            game["stage"] += 1
            open_stage(state, now)
            return
        state["phase"] = "revealing"
        game["reveal_step"] = 0
        state["deadline"] = None
    elif phase == "revealing" and game["auto"] and state["deadline"] and now >= state["deadline"]:
        await reveal(conn, code, state, "+", now)


async def reveal(
    conn, code: str, state: dict, command: str, now: float, *, auto: bool = False, reverse: bool = False
) -> None:
    game = state["game"]
    current = game["reveal"]
    size = len(game["chains"][current])
    step = game.get("reveal_step", size)
    if command == "begin":
        require(step == 0 and current == 0, "Показ уже почався")
        game.update(auto=auto, reveal_reverse=reverse, reveal_step=1)
    elif command == "auto":
        game["auto"] = not game["auto"]
    elif command == "-":
        if step > 1:
            game["reveal_step"] = step - 1
        elif current > 0:
            game["reveal"] -= 1
            game["reveal_step"] = len(game["chains"][current - 1])
    elif command == "+" and step < size:
        game["reveal_step"] = step + 1
    elif command == "+" and current + 1 < len(game["chains"]):
        game["reveal"] += 1
        game["reveal_step"] = 1
    elif command in {"+", "finish"}:
        state["phase"] = "finished"
        game["auto"] = False
        await conn.execute(
            "INSERT INTO games VALUES (?,?,?,?,?)",
            (game["id"], code, state["settings"]["mode"], now, json.dumps(game)),
        )
        await conn.executemany(
            "INSERT INTO participants VALUES (?,?)", [(game["id"], p["id"]) for p in game["players"]]
        )
    else:
        raise HTTPException(422, "Невідома дія показу")
    remaining = game.get("reveal_step", size) < len(game["chains"][game["reveal"]])
    state["deadline"] = now + 8 if game["auto"] and remaining else None
