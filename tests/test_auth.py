from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.auth import ISSUER
from tests.support import ORIGIN, seed
from tests.support import test_app as create_test_app


@pytest.mark.parametrize(
    ("fail", "expected"),
    [(None, 303), ("nonce", 401), ("iss", 401), ("aud", 401), ("exp", 401), ("state", 400)],
)
def test_telegram_flow_validation(tmp_path, fail, expected):
    app = create_test_app(tmp_path)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.PyJWK.from_json(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    from json import loads

    public = loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    public.update(kid="test-key", alg=jwk.algorithm_name)
    with TestClient(app) as client:
        start = client.get("/api/auth/login", follow_redirects=False)
        assert start.status_code == 303
        query = parse_qs(urlsplit(start.headers["location"]).query)
        assert query["code_challenge_method"] == ["S256"]
        assert query["scope"] == ["openid profile"]

        def telegram(req):
            import time

            assert req.url.host == "oauth.telegram.org"
            if req.url.path == "/token":
                form = parse_qs(req.read().decode())
                assert len(form["code_verifier"][0]) >= 43
                assert req.headers["Authorization"].startswith("Basic ")
                timestamp = int(time.time())
                claims = {
                    "iss": ISSUER,
                    "aud": "123",
                    "sub": "subject-700",
                    "id": 700,
                    "nonce": query["nonce"][0],
                    "iat": timestamp,
                    "exp": timestamp + 600,
                }
                claims.update(
                    {"exp": timestamp - 100}
                    if fail == "exp"
                    else {fail: "wrong"}
                    if fail in {"iss", "nonce", "aud"}
                    else {}
                )
                return httpx.Response(
                    200,
                    json={
                        "id_token": jwt.encode(
                            claims, key, algorithm="RS256", headers={"kid": "test-key"}
                        )
                    },
                )
            return httpx.Response(200, json={"keys": [public]})

        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(telegram))
        params = {"state": "wrong" if fail == "state" else query["state"][0], "code": "synthetic-code"}
        try:
            response = client.get("/api/auth/callback", params=params, follow_redirects=False)
            assert response.status_code == expected
            if expected == 303:
                assert "HttpOnly" in response.headers["set-cookie"]
                assert client.get("/api/me").json()["status"] == "pending"
                assert client.get("/api/rooms/ABCDEFG").status_code == 403
            assert (
                client.get("/api/auth/callback", params=params, follow_redirects=False).status_code
                == 400
            )
        finally:
            client.portal.call(app.state.http.aclose)


def test_invite_secret_stays_out_of_auth_url(tmp_path):
    app = create_test_app(tmp_path)
    with TestClient(app) as client:
        tokens = client.portal.call(seed, app, 2)
        result = client.post(
            "/api/admin/invites",
            headers={
                "Origin": ORIGIN,
                "Cookie": f"ai_phone_session={tokens[0]}",
            },
        )
        assert result.status_code == 200
        token = urlsplit(result.json()["link"]).fragment.split("=")[1]
        assert client.post("/api/auth/login", data={"invite": token}).status_code == 403
        login = client.post(
            "/api/auth/login", data={"invite": token}, headers={"Origin": ORIGIN}, follow_redirects=False
        )
        assert login.status_code == 303
        assert token not in login.headers["location"]
