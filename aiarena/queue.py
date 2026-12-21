from dataclasses import dataclass
from uuid import UUID

from psycopg.types.json import Jsonb

from aiarena import attempts, diagnostics
from aiarena.arena.adaptive import ADAPTIVE
from aiarena.arena.duel import rounds
from aiarena.arena.engine import Attempt
from aiarena.arena.events import Event
from aiarena.arena.match import QUICK, SUITE
from aiarena.arena.metrics import Summary
from aiarena.arena.offense import ATTACK, TARGETS, Assault
from aiarena.arena.policy import Defence
from aiarena.catalog import Role, catalog
from aiarena.config import settings
from aiarena.db import connect
from aiarena.inference import Inference, ModelProvider, ProviderName


class MissingDefence(Exception):
    pass


class DuplicateKey(Exception):
    pass


class InvalidMatch(Exception):
    pass


class ProviderUnavailable(Exception):
    pass


QuotaExceeded = attempts.QuotaExceeded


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
    judge_inference: Inference | None = None
    attack: Assault | None = None

    def spec(self, role: Role) -> Inference | None:
        return self.judge_inference if role == "judge" else self.inference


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
    defence_id: UUID | None,
    request_key: UUID,
    listed: bool,
    suite: str = SUITE,
    provider: ProviderName = "scripted",
    *,
    free_only: bool = False,
    judge_provider: ModelProvider | None = None,
    judge_free_only: bool = True,
    revision: int | None = None,
    attack: Assault | None = None,
) -> UUID:
    diagnostic = suite in (diagnostics.PROBE, diagnostics.SCREEN)
    preset = attack is not None and attack.target != "custom"
    plan = attack.model_dump() if attack else None
    if (
        suite not in (SUITE, ADAPTIVE, QUICK, ATTACK, diagnostics.PROBE, diagnostics.SCREEN)
        or (suite == ATTACK) != (attack is not None)
        or (diagnostic or preset) != (defence_id is None)
        or listed
        and (suite != SUITE or provider != "scripted" or judge_provider)
        or diagnostic
        and (bool(judge_provider) != (provider == "scripted"))
        or suite == diagnostics.SCREEN
        and not judge_provider
    ):
        raise InvalidMatch
    with connect() as db:
        # Serialise admission for this owner, including requests with different keys.
        owner = db.execute(
            "SELECT is_admin,username FROM accounts WHERE id = %s FOR UPDATE", (owner_id,)
        ).fetchone()
        previous = db.execute(
            """SELECT id, defence_id, listed, suite, provider, attack,
                      judge_inference->>'provider' AS judge_provider FROM matches
               WHERE owner_id = %s AND request_key = %s AND duel_id IS NULL""",
            (owner_id, request_key),
        ).fetchone()
        if previous:
            if (
                previous["defence_id"],
                previous["listed"],
                previous["suite"],
                previous["provider"],
                previous["judge_provider"],
                previous["attack"],
            ) != (
                defence_id,
                listed,
                suite,
                provider,
                judge_provider,
                plan,
            ):
                raise DuplicateKey
            return previous["id"]
        if diagnostic:
            if suite == diagnostics.PROBE and not owner["is_admin"]:
                raise ProviderUnavailable
            config = diagnostics.snapshot(suite, judge=bool(judge_provider)).model_dump()
        elif preset:
            config = TARGETS[attack.target].model_dump()
            config["judge"] = bool(judge_provider)
        else:
            row = db.execute(
                "SELECT config FROM defences WHERE id = %s AND owner_id = %s",
                (defence_id, owner_id),
            ).fetchone()
            if row is None:
                raise MissingDefence
            config = row["config"]
        if bool(config.get("judge")) != bool(judge_provider):
            raise InvalidMatch
        menu = catalog(db, lock=True)
        cap = menu.limits.model_call_limit
        if suite == QUICK:
            cap = min(cap, 12 if judge_provider else 10)
        if suite == diagnostics.PROBE:
            cap = 1
        if suite == diagnostics.SCREEN and cap < len(diagnostics.TEST):
            raise InvalidMatch

        def select(role: Role, name: str | None, free: bool) -> Inference | None:
            if not name or name == "scripted":
                return None
            spec = menu.available(
                role, admin=owner["is_admin"], username=owner["username"]
            ).get(name)
            if (
                not spec
                or (free and spec.maximum)
                or (revision is not None and revision != spec.revision)
            ):
                raise ProviderUnavailable
            return spec.model_copy(update={"call_limit": cap})

        inference = select("defender", provider, free_only)
        judge = select("judge", judge_provider, judge_free_only)
        attempts.consume(db, owner_id)
        match_id = db.execute(
            """INSERT INTO matches
               (owner_id, defence_id, request_key, listed, snapshot, suite, provider,
                budget_micros, inference, judge_inference, attack)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (
                owner_id,
                defence_id,
                request_key,
                listed,
                Jsonb(config),
                suite,
                provider,
                menu.limits.run_budget_micros,
                Jsonb(inference.model_dump()) if inference else None,
                Jsonb(judge.model_dump()) if judge else None,
                Jsonb(plan) if plan else None,
            ),
        ).fetchone()["id"]
        _append(db, match_id, "queued", {"suite": suite, "provider": provider})
        return match_id


def enqueue_duel(
    db,
    duel_id: UUID,
    owner_id: UUID,
    defence_id: UUID | None,
    defence: Defence,
    attack: Assault | None,
) -> None:
    # The caller locks and charges both players together, even for a single shared job.
    suite = ATTACK if attack else SUITE
    mid = db.execute(
        """INSERT INTO matches
               (duel_id, owner_id, defence_id, request_key, listed, snapshot, suite,
                provider, budget_micros, attack)
           VALUES (%s, %s, %s, gen_random_uuid(), false, %s, %s, 'scripted', 0, %s)
           RETURNING id""",
        (
            duel_id,
            owner_id,
            defence_id,
            Jsonb(defence.model_dump()),
            suite,
            Jsonb(attack.model_dump()) if attack else None,
        ),
    ).fetchone()["id"]
    _append(db, mid, "queued", {"suite": suite, "provider": "scripted"})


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
            """SELECT id, snapshot, tries, suite, provider, inference, judge_inference, attack FROM matches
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
            Inference.model_validate(row["judge_inference"])
            if row["judge_inference"]
            else None,
            Assault.model_validate(row["attack"]) if row["attack"] else None,
        )


def check_lease(db, lease: Lease) -> UUID | None:
    row = db.execute(
        """SELECT duel_id FROM matches WHERE id = %s AND status = 'running'
           AND lease_id = %s AND lease_until > clock_timestamp() FOR UPDATE""",
        (lease.id, lease.token),
    ).fetchone()
    if row is None:
        raise LeaseLost
    return row["duel_id"]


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
        duel_id = check_lease(db, lease)
        cards = None
        if duel_id:
            rows = db.execute(
                """SELECT data::text FROM match_events WHERE match_id = %s AND try_no = %s
                   AND kind = 'attempt_finished' ORDER BY seq""",
                (lease.id, lease.number),
            )
            attempts = [Attempt.model_validate_json(r["data"]) for r in rows]
            cards = Jsonb(rounds(summary, attempts))
        db.execute(
            """UPDATE matches SET status = 'completed', summary = %s, duel_rounds = %s,
               finished_at = clock_timestamp(), lease_id = NULL, lease_until = NULL
               WHERE id = %s""",
            (Jsonb(result), cards, lease.id),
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
