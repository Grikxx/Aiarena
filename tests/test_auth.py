import hashlib
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from aiarena.api import app
from aiarena.auth import COOKIE
from aiarena.db import connect
from aiarena.rate import consume


def test_argon2_sessions_login_changes_and_revocation(client, credentials):
    response = client.post("/api/auth/register", json=credentials)
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"id", "username", "is_admin"}
    assert response.json()["is_admin"] is False
    assert response.json()["username"] == "mina"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    token = client.cookies[COOKIE]
    with connect() as db:
        row = db.execute("SELECT password_hash FROM accounts").fetchone()
        assert row["password_hash"].startswith("$argon2id$")
        assert credentials["password"] not in row["password_hash"]
        stored = db.execute("SELECT token_digest FROM sessions").fetchone()["token_digest"]
        assert stored == hashlib.sha256(token.encode()).digest()
    assert client.get("/api/auth/me").json() == response.json()
    assert client.post("/api/auth/logout", json={}).status_code == 204
    assert (
        client.get("/api/auth/me", headers={"cookie": f"{COOKIE}={token}"}).status_code == 401
    )
    wrong = {**credentials, "password": "a wrong password"}
    r1 = client.post("/api/auth/login", json=wrong)
    r2 = client.post("/api/auth/login", json={**credentials, "username": "nonexistent"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json()
    assert client.post("/api/auth/login", json=credentials).json() == response.json()
    assert client.cookies[COOKIE] != token
    assert client.post("/api/auth/register", json=credentials).status_code == 409
    with connect() as db:
        db.execute("UPDATE sessions SET expires_at = now() - interval '1 second'")
    assert client.get("/api/auth/me").status_code == 401


def test_secure_cookie_and_origin(database, monkeypatch, credentials):
    monkeypatch.setenv("AIARENA_SECURE_COOKIES", "true")
    with TestClient(
        app, base_url="https://app.test", headers={"X-Aiarena-Request": "1"}
    ) as session:
        r = session.post(
            "/api/auth/register", json=credentials, headers={"Origin": "https://app.test"}
        )
        assert "secure" in r.headers["set-cookie"].lower()
        assert session.get("/api/auth/me").status_code == 200
        assert (
            session.post(
                "/api/auth/logout", json={}, headers={"Origin": "http://app.test"}
            ).status_code
            == 403
        )


def test_rejects_csrf_and_invalid_json_and_hides_secrets(client, caplog):
    path = "/api/auth/login"
    assert client.post(path, json={}, headers={"X-Aiarena-Request": ""}).status_code == 403
    assert (
        client.post(path, json={}, headers={"Origin": "http://another.test"}).status_code == 403
    )
    assert (
        client.post(path, json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    )
    assert client.post(path, content="form").status_code == 415
    assert client.post(path, json={"payload": "x" * 35_000}).status_code == 413
    secret = "never-print-this-credential"
    assert (
        client.post(
            path, content='{"a":1,"a":2}', headers={"content-type": "application/json"}
        ).status_code
        == 400
    )
    assert client.post(path, json={"test": "\x00"}).status_code == 400
    r = client.post(path, json={"password": secret, "username": ""})
    assert r.status_code == 422
    assert secret not in r.text + caplog.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


def test_token_bucket_is_atomic_and_refills(database):
    def take(index):
        return consume("client A", 3, 0.01)

    with ThreadPoolExecutor(max_workers=6) as pool:
        waits = list(pool.map(take, range(9)))
    assert waits.count(0) == 3
    assert all(0 <= wait <= 100 for wait in waits)
    assert consume("client B", 3, 0.01) == 0
    with connect() as db:
        db.execute("UPDATE rate_buckets SET updated_at=now()-interval '1 day'")
    assert consume("client A", 3, 0.01) == 0


def test_rate_limit_sets_retry_header(client, credentials):
    for _ in range(8):
        consume("auth-name:mina", 8, 0.1)
    response = client.post("/api/auth/register", json=credentials)
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0


def test_internal_errors_are_redacted(client, monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise RuntimeError("secret-marker-from-upstream")

    monkeypatch.setattr("aiarena.api.connect", fail)
    response = client.get("/api/health")
    assert response.status_code == 500
    assert "secret-marker-from-upstream" not in caplog.text + response.text


def test_writes_require_unambiguous_browser_headers():
    with TestClient(app) as browser:
        path = "/api/auth/login"
        required = ("X-Aiarena-Request", "1")
        local = ("Origin", "http://testserver")
        for extra in [
            [("Origin", "")],
            [("Origin", "null")],
            [("Origin", "http://testserver/form")],
            [("Origin", "http://[")],
            [local, local],
            [required],
            [("Sec-Fetch-Site", "same-origin"), ("Sec-Fetch-Site", "cross-site")],
        ]:
            response = browser.post(path, json={}, headers=[required, *extra])
            assert response.status_code == 403, extra
        assert browser.post(path, json={}, headers=[required, local]).status_code == 422
        assert browser.post(path, json={}, headers=[required]).status_code == 422

        for name, value in [
            ("Content-Type", "application/json"),
            ("Content-Length", "2"),
            ("Idempotency-Key", "123"),
        ]:
            assert (
                browser.post(
                    path, json={}, headers=[required, (name, value), (name, value)]
                ).status_code
                == 400
            )
