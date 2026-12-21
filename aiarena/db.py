import hashlib
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

MIGRATIONS = Path(__file__).with_name("migrations")


def connect():
    return psycopg.connect(
        os.getenv("DATABASE_URL", ""),
        connect_timeout=3,
        row_factory=dict_row,
        application_name="aiarena",
    )


def migrate() -> None:
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext('aiarena.migrations'))")
        db.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                name text PRIMARY KEY,
                digest text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        applied = {
            row["name"]: row["digest"] for row in db.execute("SELECT * FROM schema_migrations")
        }
        files = sorted(MIGRATIONS.glob("*.sql"))
        if sorted(applied) != [path.name for path in files[: len(applied)]]:
            raise RuntimeError("Migration history diverged")
        for path in files:
            sql = path.read_text(encoding="utf-8")
            digest = hashlib.sha256(sql.encode()).hexdigest()
            if path.name in applied:
                if applied[path.name] != digest:
                    raise RuntimeError(f"Applied migration changed: {path.name}")
                continue
            db.execute(sql)
            db.execute(
                "INSERT INTO schema_migrations (name, digest) VALUES (%s, %s)",
                (path.name, digest),
            )


if __name__ == "__main__":
    migrate()
