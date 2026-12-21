import os
from uuid import uuid4

import pytest
from psycopg import sql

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
