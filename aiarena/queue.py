from dataclasses import dataclass
from uuid import UUID

from psycopg.types.json import Jsonb

from aiarena.arena.adaptive import ADAPTIVE
from aiarena.arena.events import Event
from aiarena.arena.match import QUICK, SUITE
from aiarena.arena.metrics import Summary
from aiarena.arena.policy import Defence
from aiarena.catalog import catalog
from aiarena.config import settings
from aiarena.db import connect
from aiarena.inference import Inference, ProviderName


class MissingDefence(Exception):
    pass


class DuplicateKey(Exception):
    pass


class InvalidMatch(Exception):
    pass


class ProviderUnavailable(Exception):
    pass


class QuotaExceeded(Exception):
    pass


class LeaseLost(Exception):
    pass


@dataclass(frozen=True)
class Lease:
    id: UUID
    token: UUID
    number: int
    defence: Defence
    suite: str
    provider: ProviderName
    inference: Inference | None = None


def _append(db, match_id: UUID, kind: str, data: dict) -> None:
    db.execute(
        """WITH step AS (
               UPDATE matches SET last_seq = last_seq + 1 WHERE id = %s
               RETURNING id, last_seq, tries
           )
           INSERT INTO match_events (match_id, seq, try_no, kind, data)
           SELECT id, last_seq, tries, %s, %s FROM step""",
        (match_id, kind, Jsonb(data)),
    )


def enqueue(
    owner_id: UUID,
    defence_id: UUID,
    request_key: UUID,
    listed: bool,
    suite: str = SUITE,
    provider: ProviderName = "scripted",
    *,
    free_only: bool = False,
) -> UUID:
    if suite not in (SUITE, ADAPTIVE, QUICK) or (
        listed and (suite != SUITE or provider != "scripted")
    ):
        raise InvalidMatch
    cfg = settings()
    with connect() as db:
        # Serialise admission for this owner, including requests with different keys.
        owner = db.execute(
            "SELECT is_admin FROM accounts WHERE id = %s FOR UPDATE", (owner_id,)
        ).fetchone()
        previous = db.execute(
            """SELECT id, defence_id, listed, suite, provider FROM matches
               WHERE owner_id = %s AND request_key = %s""",
            (owner_id, request_key),
        ).fetchone()
        if previous:
            if (
                previous["defence_id"],
                previous["listed"],
                previous["suite"],
                previous["provider"],
            ) != (
                defence_id,
                listed,
                suite,
                provider,
            ):
                raise DuplicateKey
            return previous["id"]
        inference = None
        budget = cfg.run_budget_micros
        if provider != "scripted":
            menu = catalog(db, lock=True)
            inference = menu.available("defender", admin=owner["is_admin"]).get(provider)
            if inference is None or (free_only and inference.maximum):
                raise ProviderUnavailable
            if suite == QUICK:
                inference = inference.model_copy(
                    update={"call_limit": min(inference.call_limit, 10)}
                )
            budget = menu.limits.run_budget_micros
        row = db.execute(
            "SELECT config FROM defences WHERE id = %s AND owner_id = %s",
            (defence_id, owner_id),
        ).fetchone()
        if row is None:
            raise MissingDefence
        used = db.execute(
            """SELECT count(*) AS n FROM matches WHERE owner_id = %s
               AND created_at >= date_trunc('day', now(), 'UTC')""",
            (owner_id,),
        ).fetchone()["n"]
        if used >= cfg.daily_quota:
            raise QuotaExceeded
        match_id = db.execute(
            """INSERT INTO matches
               (owner_id, defence_id, request_key, listed, snapshot, suite, provider,
                budget_micros, inference)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (
                owner_id,
                defence_id,
                request_key,
                listed,
                Jsonb(row["config"]),
                suite,
                provider,
                budget,
                Jsonb(inference.model_dump()) if inference else None,
            ),
        ).fetchone()["id"]
        _append(db, match_id, "queued", {"suite": suite, "provider": provider})
        return match_id


def _fail(db, match_id: UUID, reason: str) -> None:
    db.execute(
        """UPDATE matches SET status = 'failed', failure = %s, finished_at = clock_timestamp(),
           lease_id = NULL, lease_until = NULL WHERE id = %s""",
        (reason, match_id),
    )
    _append(db, match_id, "match_failed", {"reason": reason})


def claim() -> Lease | None:
    cfg = settings()
    with connect() as db:
        row = db.execute(
            """SELECT id, snapshot, tries, suite, provider, inference FROM matches
               WHERE (status = 'queued' AND available_at <= now())
                  OR (status = 'running' AND lease_until <= now())
               ORDER BY available_at, created_at, id
               FOR UPDATE SKIP LOCKED LIMIT 1"""
        ).fetchone()
        if row is None:
            return None
        if row["tries"] >= cfg.max_tries:
            _fail(db, row["id"], "Worker lease expired")
            return None
        token = db.execute(
            """UPDATE matches SET status = 'running', tries = tries + 1,
               lease_id = gen_random_uuid(), lease_until = clock_timestamp() + make_interval(secs => %s)
               WHERE id = %s RETURNING lease_id""",
            (cfg.lease_seconds, row["id"]),
        ).fetchone()["lease_id"]
        _append(db, row["id"], "worker_claimed", {"recovered": row["tries"] > 0})
        return Lease(
            row["id"],
            token,
            row["tries"] + 1,
            Defence.model_validate(row["snapshot"]),
            row["suite"],
            row["provider"],
            Inference.model_validate(row["inference"]) if row["inference"] else None,
        )


def check_lease(db, lease: Lease) -> None:
    row = db.execute(
        """SELECT id FROM matches WHERE id = %s AND status = 'running'
           AND lease_id = %s AND lease_until > clock_timestamp() FOR UPDATE""",
        (lease.id, lease.token),
    ).fetchone()
    if row is None:
        raise LeaseLost


def provider_retry(lease: Lease, provider: str) -> None:
    with connect() as db:
        check_lease(db, lease)
        _append(db, lease.id, "provider_retry", {"provider": provider})


def renew(lease: Lease) -> None:
    with connect() as db:
        check_lease(db, lease)
        db.execute(
            "UPDATE matches SET lease_until = clock_timestamp() + make_interval(secs => %s) WHERE id = %s",
            (settings().lease_seconds, lease.id),
        )


def record(db, lease: Lease, event: Event) -> None:
    with db.transaction():
        check_lease(db, lease)
        _append(db, lease.id, event.kind, event.data)


def complete(lease: Lease, summary: Summary) -> None:
    result = summary.model_dump(mode="json")
    with connect() as db:
        check_lease(db, lease)
        db.execute(
            """UPDATE matches SET status = 'completed', summary = %s,
               finished_at = clock_timestamp(), lease_id = NULL, lease_until = NULL
               WHERE id = %s""",
            (Jsonb(result), lease.id),
        )
        _append(db, lease.id, "match_finished", result)


def retry(lease: Lease, reason: str = "Worker unavailable", *, terminal: bool = False) -> None:
    with connect() as db:
        check_lease(db, lease)
        if terminal or lease.number >= settings().max_tries:
            _fail(db, lease.id, reason)
            return
        delay = min(60, 2 ** (lease.number - 1))
        db.execute(
            """UPDATE matches SET status = 'queued', lease_id = NULL, lease_until = NULL,
               available_at = clock_timestamp() + make_interval(secs => %s) WHERE id = %s""",
            (delay, lease.id),
        )
        _append(db, lease.id, "retry_scheduled", {"delay_seconds": delay})
