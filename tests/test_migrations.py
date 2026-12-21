import pytest
from fastapi.testclient import TestClient

from parapet.api import app
from parapet.db import MIGRATIONS, connect, migrate


def test_migrations_are_idempotent(database):
    migrate()
    with connect() as db:
        rows = db.execute("SELECT name FROM schema_migrations").fetchall()
    assert sorted(row["name"] for row in rows) == sorted(
        f.name for f in MIGRATIONS.glob("*.sql")
    )
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}


def test_modified_migration_is_rejected(database):
    with connect() as db:
        db.execute("UPDATE schema_migrations SET digest = 'changed'")
    with pytest.raises(RuntimeError, match="Applied migration changed"):
        migrate()
