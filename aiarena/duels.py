"""One consent transaction per challenge. A guest can only accept for themselves."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from aiarena import attempts, queue
from aiarena.arena.duel import Role
from aiarena.arena.offense import TARGETS, Assault, Deck
from aiarena.arena.policy import Defence
from aiarena.auth import User
from aiarena.db import connect
from aiarena.rate import limit

router = APIRouter(prefix="/api/duels")


class Pick(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_id: UUID


class Invite(Pick):
    opponent: str = Field(pattern=r"^[a-zA-Z0-9_]{3,28}$")
    host_role: Role
    guest_role: Role


def snapshot(db, owner: UUID, role: Role, entry: UUID) -> dict:
    query = (
        "SELECT config FROM attacks WHERE id = %s AND owner_id = %s"
        if role == "attack"
        else "SELECT config FROM defences WHERE id = %s AND owner_id = %s"
    )
    row = db.execute(query, (entry, owner)).fetchone()
    if not row:
        raise HTTPException(404, "Saved entry unavailable.")
    if row["config"].get("judge"):
        raise HTTPException(422, "Choose a defence without a model judge.")
    return {"id": str(entry), "config": row["config"]}


@router.post("", status_code=201)
def invite(data: Invite, user: User, idempotency_key: Annotated[UUID, Header()]):
    limit(f"invite:{user.id}", 6, 0.05)
    with connect() as db:
        other = db.execute(
            "SELECT id FROM accounts WHERE username = %s", (data.opponent.lower(),)
        ).fetchone()
        if not other or other["id"] == user.id:
            raise HTTPException(422, "Enter another player's exact username.")
        pair = (user.id, other["id"])
        db.execute("SELECT id FROM accounts WHERE id IN (%s,%s) ORDER BY id FOR UPDATE", pair)
        previous = db.execute(
            """SELECT id, guest_id, host_role, guest_role, host_entry->>'id' AS entry_id
               FROM duels WHERE host_id = %s AND request_key = %s""",
            (user.id, idempotency_key),
        ).fetchone()
        if previous:
            if (
                previous["guest_id"],
                previous["host_role"],
                previous["guest_role"],
                previous["entry_id"],
            ) != (other["id"], data.host_role, data.guest_role, str(data.entry_id)):
                raise HTTPException(409, "Request key already used for a different challenge.")
            return {"id": previous["id"]}
        pending = db.execute(
            """SELECT count(*) AS sent, bool_or(guest_id = %s) AS duplicate
               FROM duels WHERE host_id = %s AND state = 'pending' AND expires_at > now()""",
            (other["id"], user.id),
        ).fetchone()
        if pending["duplicate"] or pending["sent"] >= 10:
            raise HTTPException(
                409, "Already invited or ten pending invitations. Check your inbox."
            )
        entry = snapshot(db, user.id, data.host_role, data.entry_id)
        return db.execute(
            """INSERT INTO duels (host_id,guest_id,host_role,guest_role,request_key,host_entry)
               VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
            (*pair, data.host_role, data.guest_role, idempotency_key, Jsonb(entry)),
        ).fetchone()


def schedule(db, duel: dict, guest: dict) -> None:
    host = duel["host_entry"]
    home, away = duel["host_id"], duel["guest_id"]
    if duel["host_role"] == duel["guest_role"]:
        for owner, pick in [(home, host), (away, guest)]:
            if duel["host_role"] == "attack":
                attack = Assault(target="rookie", deck=Deck.model_validate(pick["config"]))
                queue.enqueue_duel(db, duel["id"], owner, None, TARGETS["rookie"], attack)
            else:
                defence = Defence.model_validate(pick["config"])
                queue.enqueue_duel(db, duel["id"], owner, UUID(pick["id"]), defence, None)
    else:
        player, shield, deck = (
            (home, host, guest) if duel["host_role"] == "defend" else (away, guest, host)
        )
        queue.enqueue_duel(
            db,
            duel["id"],
            player,
            UUID(shield["id"]),
            Defence.model_validate(shield["config"]),
            Assault(target="custom", deck=Deck.model_validate(deck["config"])),
        )


def locked(db, duel_id: UUID, player: UUID, *, host: bool = False) -> dict:
    row = db.execute(
        "SELECT * FROM duels WHERE id = %s AND %s IN (host_id,guest_id) FOR UPDATE",
        (duel_id, player),
    ).fetchone()
    if not row or row["host_id" if host else "guest_id"] != player:
        raise HTTPException(404, "Challenge unavailable.")
    return row


def require_pending(db, duel: dict) -> None:
    if (
        duel["state"] != "pending"
        or db.execute(
            "SELECT clock_timestamp() >= %s AS expired", (duel["expires_at"],)
        ).fetchone()["expired"]
    ):
        raise HTTPException(409, "Challenge closed or expired. Refresh your inbox.")


@router.post("/{duel_id}/accept", status_code=202)
def accept(duel_id: UUID, data: Pick, user: User):
    limit(f"start:{user.id}", 8, 0.25)
    with connect() as db:
        duel = locked(db, duel_id, user.id)
        if duel["state"] == "accepted" and duel["guest_entry"]["id"] == str(data.entry_id):
            return {"id": duel_id}
        require_pending(db, duel)
        guest = snapshot(db, user.id, duel["guest_role"], data.entry_id)
        try:
            for player in sorted((duel["host_id"], user.id)):
                attempts.consume(db, player)
        except attempts.QuotaExceeded:
            raise HTTPException(429, "Both players need a remaining attempt.") from None
        # Account locks can wait beyond the invitation deadline.
        require_pending(db, duel)
        db.execute(
            "UPDATE duels SET state = 'accepted', guest_entry = %s WHERE id = %s",
            (Jsonb(guest), duel_id),
        )
        schedule(db, duel, guest)
    return {"id": duel_id}


@router.post("/{duel_id}/{action}")
def close(duel_id: UUID, action: Literal["cancel", "decline"], user: User):
    state = "cancelled" if action == "cancel" else "declined"
    with connect() as db:
        duel = locked(db, duel_id, user.id, host=action == "cancel")
        if duel["state"] != state:
            require_pending(db, duel)
            db.execute("UPDATE duels SET state = %s WHERE id = %s", (state, duel_id))
    return {"id": duel_id}
