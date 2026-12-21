import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from parapet.api import app
from parapet.config import settings
from parapet.db import connect, migrate


@pytest.fixture
def database(monkeypatch):
    if os.environ.get("PARAPET_TEST_DATABASE") != "1":
        pytest.skip("Set PARAPET_TEST_DATABASE=1 to run PostgreSQL tests")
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
def reset_settings():
    settings.cache_clear()
    yield
    settings.cache_clear()


@pytest.fixture
def credentials():
    return {"username": "Mina", "password": "an example passphrase"}


@pytest.fixture
def client(database):
    with TestClient(app, headers={"X-Parapet-Request": "1"}) as session:
        yield session


@pytest.fixture
def signed_in(client, credentials):
    response = client.post("/api/auth/register", json=credentials)
    assert response.status_code == 201, response.text
    return client
