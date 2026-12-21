import os
import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from aiarena import vault
from aiarena.admin import set_admin
from aiarena.api import app
from aiarena.benchmark import BASELINES
from aiarena.config import settings
from aiarena.db import connect, migrate


@pytest.fixture
def database(monkeypatch):
    if os.environ.get("AIARENA_TEST_DATABASE") != "1":
        pytest.skip("Set AIARENA_TEST_DATABASE=1 to run PostgreSQL tests")
    schema = f"test_{uuid4().hex}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with connect() as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    try:
        migrate()
        yield
    finally:
        with connect() as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture(autouse=True)
def reset_settings(monkeypatch):
    # Developer credentials and model selections never apply to the test suite.
    for name in (
        "VAULT_PRIVATE_KEY",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "LOCAL_MODEL",
        "MODEL_CALL_LIMIT",
        "RUN_BUDGET_MICROS",
        "DAILY_SPEND_MICROS",
        "OPENAI_INPUT_MICROS_PER_1K",
        "OPENAI_OUTPUT_MICROS_PER_1K",
    ):
        monkeypatch.delenv("AIARENA_" + name, raising=False)
    settings.cache_clear()
    yield
    settings.cache_clear()


@pytest.fixture
def saved(database):
    with connect() as db:
        user = db.execute(
            "INSERT INTO accounts (username,password_hash) VALUES ('test','unused') RETURNING id"
        ).fetchone()["id"]
        defence = db.execute(
            "INSERT INTO defences(owner_id,config) VALUES (%s,%s) RETURNING id",
            (user, Jsonb(BASELINES[1].model_dump())),
        ).fetchone()["id"]
    return user, defence


@pytest.fixture
def credentials():
    return {"username": "Mina", "password": "an example passphrase"}


@pytest.fixture
def client(database):
    with TestClient(app, headers={"X-Aiarena-Request": "1"}) as session:
        yield session


@pytest.fixture
def signed_in(client, credentials):
    response = client.post("/api/auth/register", json=credentials)
    assert response.status_code == 201, response.text
    return client


@pytest.fixture
def admin(database, credentials, monkeypatch):
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))
    vault.publish()
    with TestClient(
        app, base_url="http://localhost", headers={"X-Aiarena-Request": "1"}
    ) as session:
        assert session.post("/api/auth/register", json=credentials).status_code == 201
        assert set_admin(credentials["username"], True)
        assert session.post("/api/auth/login", json=credentials).json()["is_admin"]
        yield session
