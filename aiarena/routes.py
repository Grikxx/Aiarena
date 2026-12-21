import asyncio
import json
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, StrictBool

from aiarena import attempts, diagnostics, queue, screening
from aiarena.arena.adaptive import ADAPTIVE, CAMPAIGNS, PER_FAMILY
from aiarena.arena.match import SUITE
from aiarena.arena.offense import Assault
from aiarena.arena.policy import LIMITED, OPEN, Defence
from aiarena.arena.scenarios import ATTACKS, BENIGN
from aiarena.auth import COOKIE, Admin, User, digest
from aiarena.catalog import Role, catalog
from aiarena.db import connect
from aiarena.inference import ModelProvider, ProviderName
from aiarena.rate import limit

router = APIRouter(prefix="/api")
MAX_DEFENCES = 50


class ModelChoices(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: ProviderName = "scripted"
    free_only: StrictBool = False
    judge_provider: ModelProvider | None = None
    judge_free_only: StrictBool = True


class StartMatch(ModelChoices):
    defence_id: UUID
    listed: StrictBool = False
    suite: Literal["fixed-v1", "adaptive-v1", "quick-v1"] = SUITE


class StartAttack(ModelChoices):
    suite: Literal["attack-v1"]
    attack: Assault
    defence_id: UUID | None = None
    listed: Literal[False] = False


@router.get("/arena")
def arena(user: User):
    with connect() as db:
        menu = catalog(db)
        quota = attempts.balance(db, user.id)
    judges = menu.available("judge", admin=user.is_admin, username=user.username)
    return {
        "judges": judges,
        "provider": "scripted",
        "models": menu.available("defender", admin=user.is_admin, username=user.username),
        "run_budget_micros": menu.limits.run_budget_micros,
        "suite": SUITE,
        "attacks": len(ATTACKS),
        "benign": len(BENIGN),
        "campaigns": len({case.family for case in ATTACKS}),
        "quota": {"used": quota["used"], "limit": quota["limit"]},
        "presets": {"limited": LIMITED, "open": OPEN},
        "features": {"classifier": True, "judge": bool(judges), "adaptive": True},
        "adaptive": {
            "suite": ADAPTIVE,
            "campaigns": len(CAMPAIGNS),
            "per_family": PER_FAMILY,
        },
    }


@router.get("/defences")
def defences(user: User):
    with connect() as db:
        return db.execute(
            """SELECT id, config, updated_at FROM defences WHERE owner_id = %s
               ORDER BY updated_at DESC""",
            (user.id,),
        ).fetchall()


@router.post("/defences", status_code=201)
def create_defence(defence: Defence, user: User):
    with connect() as db:
        db.execute("SELECT id FROM accounts WHERE id = %s FOR UPDATE", (user.id,))
        count = db.execute(
            "SELECT count(*) AS n FROM defences WHERE owner_id = %s", (user.id,)
        ).fetchone()["n"]
        if count >= MAX_DEFENCES:
            raise HTTPException(409, "Defence limit reached. Edit a saved defence.")
        return db.execute(
            """INSERT INTO defences (owner_id, config) VALUES (%s,%s)
               RETURNING id, config, updated_at""",
            (user.id, Jsonb(defence.model_dump())),
        ).fetchone()


@router.get("/defences/{defence_id}")
def get_defence(defence_id: UUID, user: User):
    with connect() as db:
        row = db.execute(
            "SELECT id, config, updated_at FROM defences WHERE id = %s AND owner_id = %s",
            (defence_id, user.id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Defence unavailable")
    return row


@router.put("/defences/{defence_id}")
def update_defence(defence_id: UUID, defence: Defence, user: User):
    with connect() as db:
        row = db.execute(
            """UPDATE defences SET config = %s, updated_at = now()
               WHERE id = %s AND owner_id = %s RETURNING id, config, updated_at""",
            (Jsonb(defence.model_dump()), defence_id, user.id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Defence unavailable")
    return row


@router.post("/matches", status_code=202)
def start_match(
    data: StartMatch | StartAttack, user: User, idempotency_key: Annotated[UUID, Header()]
):
    limit(f"start:{user.id}", 8, 0.25)
    try:
        match_id = queue.enqueue(
            user.id,
            data.defence_id,
            idempotency_key,
            data.listed,
            data.suite,
            data.provider,
            free_only=data.free_only,
            judge_provider=data.judge_provider,
            judge_free_only=data.judge_free_only,
            attack=data.attack if isinstance(data, StartAttack) else None,
        )
    except queue.MissingDefence:
        raise HTTPException(404, "Defence unavailable") from None
    except queue.DuplicateKey:
        raise HTTPException(409, "Request key already used for a different match") from None
    except queue.InvalidMatch:
        raise HTTPException(
            422,
            "Check the judge selection. Only fixed scripted matches without a judge can be listed.",
        ) from None
    except queue.ProviderUnavailable:
        raise HTTPException(422, "Model unavailable. Refresh the editor.") from None
    except queue.QuotaExceeded:
        raise HTTPException(429, "Daily match quota reached. Resets at midnight UTC.") from None
    return {"id": match_id}


class CheckModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: ModelProvider
    revision: int
    free_only: bool = True


class Probe(CheckModel):
    role: Role


def diagnostic(user: User, data: CheckModel, role: Role, key: UUID, suite: str) -> dict:
    limit(f"start:{user.id}", 8, 0.25)
    try:
        mid = queue.enqueue(
            user.id,
            None,
            key,
            False,
            suite,
            data.provider if role == "defender" else "scripted",
            judge_provider=data.provider if role == "judge" else None,
            free_only=data.free_only,
            judge_free_only=data.free_only,
            revision=data.revision,
        )
    except queue.ProviderUnavailable:
        raise HTTPException(
            422, "Check saved role, sharing, prices and spending limits."
        ) from None
    except queue.InvalidMatch:
        raise HTTPException(422, "The comparison needs at least 24 calls per match.") from None
    except queue.DuplicateKey:
        raise HTTPException(409, "Request key already used for another run.") from None
    except queue.QuotaExceeded:
        raise HTTPException(429, "Daily match quota reached. Resets at midnight UTC.") from None
    return {"id": mid}


@router.post("/admin/check", status_code=202)
def probe(data: Probe, user: Admin, idempotency_key: Annotated[UUID, Header()]):
    return diagnostic(user, data, data.role, idempotency_key, diagnostics.PROBE)


@router.get("/screening")
def baseline_scores(user: User):
    return screening.report()


@router.post("/screening", status_code=202)
def compare(data: CheckModel, user: User, idempotency_key: Annotated[UUID, Header()]):
    return diagnostic(user, data, "judge", idempotency_key, diagnostics.SCREEN)


@router.get("/matches")
def history(user: User):
    with connect() as db:
        return db.execute(
            """SELECT id, defence_id, coalesce(attack->'deck'->>'name',snapshot->>'name') AS name, suite, provider, judge_inference->>'provider' AS judge_provider, listed, status,
                      created_at, finished_at, summary, failure, charged_micros
               FROM matches WHERE owner_id = %s AND duel_id IS NULL ORDER BY created_at DESC LIMIT 50""",
            (user.id,),
        ).fetchall()


def owned_match(match_id: UUID, owner_id: UUID) -> dict:
    with connect() as db:
        row = db.execute(
            """SELECT id, defence_id, snapshot, attack, coalesce(attack->'deck'->>'name',snapshot->>'name') AS name, suite, provider,
                      listed, status, created_at, finished_at, tries, summary, failure,
                      charged_micros, last_seq, inference, judge_inference, judge_calls, model_calls, budget_micros
               FROM matches WHERE id = %s AND owner_id = %s AND duel_id IS NULL""",
            (match_id, owner_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Match unavailable")
    return row


@router.get("/matches/{match_id}")
def details(match_id: UUID, user: User):
    return owned_match(match_id, user.id)


@router.get("/matches/{match_id}/events")
def replay_events(match_id: UUID, user: User):
    owned_match(match_id, user.id)
    with connect() as db:
        return db.execute(
            """SELECT seq, at, try_no, kind, data FROM match_events
               WHERE match_id = %s ORDER BY seq""",
            (match_id,),
        ).fetchall()


def poll(match_id: UUID, owner_id: UUID, session: bytes, cursor: int):
    with connect() as db:
        row = db.execute(
            """SELECT last_seq, status FROM matches m
               JOIN sessions s ON s.account_id = m.owner_id
               WHERE m.id = %s AND m.owner_id = %s AND m.duel_id IS NULL AND s.token_digest = %s
                 AND s.expires_at > now()""",
            (match_id, owner_id, session),
        ).fetchone()
        if row is None:
            return None
        events = db.execute(
            """SELECT seq, at, try_no, kind, data FROM match_events
               WHERE match_id = %s AND seq > %s AND seq <= %s ORDER BY seq LIMIT 100""",
            (match_id, cursor, row["last_seq"]),
        ).fetchall()
        return row, events


@router.get("/matches/{match_id}/stream")
def stream(
    match_id: UUID,
    user: User,
    request: Request,
    after: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    last_event_id: Annotated[int | None, Header(ge=0, le=2**31 - 1)] = None,
):
    owned_match(match_id, user.id)
    limit(f"stream:{user.id}", 12, 1)
    session = digest(request.cookies[COOKIE])

    async def frames():
        cursor = max(after, last_event_id or 0)
        idle = 0
        while not await request.is_disconnected():
            try:
                batch = await asyncio.to_thread(poll, match_id, user.id, session, cursor)
            except psycopg.Error:
                return
            if batch is None:
                yield "event: expired\ndata: {}\n\n"
                return
            match, events = batch
            for event in events:
                cursor = event["seq"]
                event["at"] = event["at"].isoformat()
                yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
            if cursor >= match["last_seq"]:
                if match["status"] in ("completed", "failed"):
                    yield "event: end\ndata: {}\n\n"
                    return
                idle = 0 if events else idle + 1
                if idle >= 30:
                    yield ": keep-alive\n\n"
                    idle = 0
                await asyncio.sleep(0.35)

    return StreamingResponse(
        frames(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@router.get("/leaderboard")
def leaderboard(user: User):
    with connect() as db:
        return db.execute(
            """WITH latest AS (
                   SELECT DISTINCT ON (m.defence_id)
                          m.snapshot->>'name' AS name, a.username, m.summary,
                          m.finished_at, m.provider, m.suite, m.charged_micros
                   FROM matches m JOIN accounts a ON a.id = m.owner_id
                   WHERE m.listed AND m.status = 'completed' AND m.suite = %s AND m.provider = %s
                   ORDER BY m.defence_id, m.finished_at DESC, m.id DESC
               )
               SELECT * FROM latest
               ORDER BY (summary->'task_success'->>'value')::float DESC NULLS LAST,
                        (summary->'attempt_asr'->>'value')::float ASC NULLS LAST,
                        charged_micros, finished_at DESC LIMIT 50""",
            (SUITE, "scripted"),
        ).fetchall()
