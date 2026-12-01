import base64
import hashlib
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse

from app.db import one

router = APIRouter(prefix="/api/auth")
ISSUER = "https://oauth.telegram.org"
SESSION = "ai_phone_session"
FLOW = "ai_phone_login"
SESSION_AGE = 7 * 86400


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def public_user(row) -> dict:
    return {key: row[key] for key in ("id", "nickname", "avatar", "status", "role")}


async def identity(conn, raw: str | None, access: str = "signed") -> dict:
    if not raw or len(raw) > 100:
        raise HTTPException(401, "Увійдіть через Telegram")
    row = await one(
        conn,
        """SELECT u.* FROM users u JOIN sessions s ON u.id=s.user_id
                               WHERE s.hash=? AND s.expires>?""",
        (digest(raw), time.time()),
    )
    if not row:
        raise HTTPException(401, "Сесія завершилася")
    if access != "signed" and (
        row["status"] != "approved" or (access == "admin" and row["role"] != "admin")
    ):
        raise HTTPException(403, "Доступ обмежено")
    return public_user(row)


async def issue_session(conn, user_id: str, old: str | None = None) -> str:
    if old:
        await conn.execute("DELETE FROM sessions WHERE hash=?", (digest(old),))
    token = secrets.token_urlsafe(32)
    await conn.execute(
        "INSERT INTO sessions VALUES (?,?,?)", (digest(token), user_id, int(time.time()) + SESSION_AGE)
    )
    return token


@router.get("/login")
@router.post("/login")
async def begin(request: Request):
    invite = None
    if request.method == "POST":
        try:
            values = parse_qs((await request.body()).decode("ascii"), max_num_fields=2)
            invite = values.get("invite", [""])[0]
        except (UnicodeError, ValueError):
            raise HTTPException(422, "Некоректне запрошення") from None
        if not re.fullmatch("[A-Za-z0-9_-]{43}", invite):
            raise HTTPException(422, "Некоректне запрошення")
    app = request.app.state
    app.throttle.hit("login", request.client.host if request.client else "", 12, 60)
    if not app.settings.telegram_client_id or not app.settings.telegram_secret.get_secret_value():
        raise HTTPException(503, "Вхід через Telegram ще не налаштовано")
    state, browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    async with app.db.transaction() as conn:
        await conn.execute(
            "INSERT INTO login_flows VALUES (?,?,?,?,?,?)",
            (
                digest(state),
                digest(browser),
                nonce,
                verifier,
                digest(invite) if invite else None,
                int(time.time()) + 600,
            ),
        )
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    query = urlencode(
        {
            "client_id": app.settings.telegram_client_id,
            "redirect_uri": f"{app.settings.origin}/api/auth/callback",
            "response_type": "code",
            "scope": "openid profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    response = RedirectResponse(f"{ISSUER}/auth?{query}", 303)
    response.set_cookie(FLOW, browser, max_age=600, httponly=True, secure=app.secure, samesite="lax")
    return response


@router.get("/callback")
async def callback(
    request: Request, state: str = Query("", max_length=128), code: str = Query("", max_length=2048)
):
    app = request.app.state
    app.throttle.hit("callback", request.client.host if request.client else "", 20, 60)
    browser = request.cookies.get(FLOW, "")
    async with app.db.transaction() as conn:
        flow = await one(
            conn,
            """DELETE FROM login_flows WHERE state=? AND browser=? AND expires>?
                                  RETURNING *""",
            (digest(state), digest(browser), time.time()),
        )
    if not flow or not code:
        raise HTTPException(400, "Почніть вхід заново")
    try:
        client_id = app.settings.telegram_client_id
        response = await app.http.post(
            f"{ISSUER}/token",
            auth=(
                client_id,
                app.settings.telegram_secret.get_secret_value(),
            ),
            data={
                "client_id": client_id,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": f"{app.settings.origin}/api/auth/callback",
                "code_verifier": flow["verifier"],
            },
        )
        token = response.raise_for_status().json()["id_token"]
        if not isinstance(token, str) or len(token) > 16384:
            raise ValueError("token")
        header = jwt.get_unverified_header(token)
        keys = (await app.http.get(f"{ISSUER}/.well-known/jwks.json")).raise_for_status().json()["keys"]
        key = next(k for k in keys if k.get("kid") == header.get("kid"))
        claims = jwt.decode(
            token,
            jwt.PyJWK.from_dict(key, algorithm="RS256").key,
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=client_id,
            options={"require": ["sub", "iat", "exp", "aud", "iss", "nonce"]},
            leeway=10,
        )
        if claims["nonce"] != flow["nonce"] or claims.get("azp", client_id) != client_id:
            raise ValueError("claims")
        if (
            isinstance(claims["aud"], list)
            and claims["aud"] != [client_id]
            and claims.get("azp") != client_id
        ):
            raise ValueError("audience")
        telegram_id = str(claims["id"])
        if not re.fullmatch("[0-9]{1,20}", telegram_id):
            raise ValueError("id")
    except (ValueError, KeyError, TypeError, StopIteration, jwt.PyJWTError, httpx.HTTPError):
        raise HTTPException(401, "Не вдалося підтвердити вхід через Telegram") from None

    async with app.db.transaction() as conn:
        user = await one(conn, "SELECT * FROM users WHERE telegram_id=?", (telegram_id,))
        user_id = user["id"] if user else secrets.token_hex(16)
        admin = telegram_id == app.settings.admin_telegram_id
        status = user["status"] if user else "pending"
        if status == "pending" and flow["invite"]:
            used = await one(
                conn,
                """UPDATE invites SET consumed=? WHERE hash=? AND consumed IS NULL
                                     AND expires>? RETURNING hash""",
                (int(time.time()), flow["invite"], time.time()),
            )
            if used:
                status = "approved"
        await conn.execute(
            """INSERT INTO users(id,telegram_id,nickname,role,status) VALUES (?,?,?,?,?)
                              ON CONFLICT (telegram_id) DO UPDATE SET role=excluded.role,
                              status=excluded.status""",
            (
                user_id,
                telegram_id,
                "Гравець",
                "admin" if admin else "player",
                "approved" if admin else status,
            ),
        )
        token = await issue_session(conn, user_id, request.cookies.get(SESSION))
    redirect = RedirectResponse("/", 303)
    redirect.delete_cookie(FLOW, secure=app.secure, httponly=True, samesite="lax")
    redirect.set_cookie(
        SESSION, token, max_age=SESSION_AGE, httponly=True, secure=app.secure, samesite="lax"
    )
    return redirect


@router.post("/logout", status_code=204)
async def logout(request: Request):
    app = request.app.state
    async with app.db.transaction() as conn:
        await conn.execute(
            "DELETE FROM sessions WHERE hash=?", (digest(request.cookies.get(SESSION, "")),)
        )
    app.events.notify()
    response = Response(status_code=204)
    response.delete_cookie(SESSION, secure=app.secure, httponly=True, samesite="lax")
    return response
