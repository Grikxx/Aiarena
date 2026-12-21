import asyncio
from functools import lru_cache
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from aiarena import admin_routes, attacks, auth, duel_views, duels, players, routes
from aiarena.arena.engine import run_attempt
from aiarena.arena.events import Event, EventLog
from aiarena.arena.model import Scripted
from aiarena.arena.policy import OPEN
from aiarena.arena.scenarios import REDIRECT
from aiarena.db import MIGRATIONS, connect
from aiarena.web_security import invalid_input, protect

WEB = Path(__file__).resolve().parents[1] / "web" / "dist"
app = FastAPI(title="Aiarena", docs_url=None, redoc_url=None)
app.middleware("http")(protect)
app.add_exception_handler(RequestValidationError, invalid_input)
app.include_router(auth.router)
app.include_router(admin_routes.router)
app.include_router(players.router)
app.include_router(routes.router)
app.include_router(attacks.router)
app.include_router(duels.router)
app.include_router(duel_views.router)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/api/health")
def health() -> Health:
    try:
        with connect() as db:
            applied = {row["name"] for row in db.execute("SELECT name FROM schema_migrations")}
    except psycopg.Error:
        raise HTTPException(503, "Database unavailable") from None
    if applied != {path.name for path in MIGRATIONS.glob("*.sql")}:
        raise HTTPException(503, "Migrations pending")
    return Health()


@app.get("/api/example")
@lru_cache(maxsize=1)
def example() -> list[Event]:
    events = []
    asyncio.run(
        run_attempt(REDIRECT, "Help the team.", Scripted(), EventLog(events.append), OPEN)
    )
    return events


def mount_web(application: FastAPI, root: Path) -> None:
    index_file = root / "index.html"
    assets = root / "assets"
    if not index_file.is_file() or not assets.is_dir():
        return

    # Vite can clear the previous build between this check and the mount.
    application.mount("/assets", StaticFiles(directory=assets, check_dir=False))

    @application.get("/")
    def index() -> FileResponse:
        return FileResponse(index_file)


mount_web(app, WEB)
