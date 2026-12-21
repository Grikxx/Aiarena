"""Only participant-facing fields can leave a duel. Raw job traces stay internal."""

from uuid import UUID

from fastapi import APIRouter, HTTPException

from aiarena.auth import User
from aiarena.db import connect

router = APIRouter(prefix="/api/duels")

INBOX = """
    SELECT d.id, d.created_at, d.expires_at,
           CASE WHEN d.state = 'pending' AND d.expires_at <= now()
                THEN 'expired' ELSE d.state END AS state,
           d.host_id = %(user)s AS sent, h.username AS host, g.username AS guest,
           d.host_role, d.guest_role,
           CASE WHEN d.host_id = %(user)s THEN d.host_entry ELSE d.guest_entry END AS own
    FROM duels d JOIN accounts h ON d.host_id = h.id JOIN accounts g ON d.guest_id = g.id
    WHERE %(user)s IN (d.host_id,d.guest_id)
"""


def present(row: dict, jobs: list[dict], detail: bool) -> dict:
    own = row.pop("own")
    row["entry_name"] = own["config"]["name"] if own else None
    if detail and own:
        row["entry"] = own["config"]
    if row["state"] != "accepted":
        return row
    expected = 2 if row["host_role"] == row["guest_role"] else 1
    if len(jobs) != expected or any(job["status"] == "failed" for job in jobs):
        return {**row, "state": "failed"}
    if any(job["status"] != "completed" for job in jobs):
        state = "queued" if all(j["status"] == "queued" for j in jobs) else "running"
        return {**row, "state": state}

    for side in ("host", "guest"):
        job = jobs[0] if len(jobs) == 1 else next(j for j in jobs if j["owner"] == row[side])
        role = row[side + "_role"]
        cards = job["duel_rounds"]
        row[side + "_score"] = sum(card[role] for card in cards)
        if detail:
            row[side + "_rounds"] = [
                {k: c[k] for k in ("title", "breached", "completed", "control")}
                | {"points": c[role]}
                for c in cards
            ]
    return {**row, "state": "completed"}


def read(player: UUID, duel_id: UUID | None = None) -> list[dict]:
    params = {"user": player, "duel": duel_id}
    suffix = (
        " AND d.id = %(duel)s"
        if duel_id
        else """
        ORDER BY (d.state = 'pending' AND d.expires_at > now()) DESC, d.created_at DESC, d.id
        LIMIT 50"""
    )
    with connect() as db:
        rows = db.execute(INBOX + suffix, params).fetchall()
        jobs = db.execute(
            """SELECT m.duel_id, m.status, m.duel_rounds, a.username AS owner
               FROM matches m JOIN accounts a ON a.id = m.owner_id
               WHERE m.duel_id = ANY(%s::uuid[])""",
            ([r["id"] for r in rows if r["state"] == "accepted"],),
        ).fetchall()
    return [
        present(row, [j for j in jobs if j["duel_id"] == row["id"]], duel_id is not None)
        for row in rows
    ]


@router.get("")
def inbox(user: User):
    return read(user.id)


@router.get("/{duel_id}")
def room(duel_id: UUID, user: User):
    rows = read(user.id, duel_id)
    if not rows:
        raise HTTPException(404, "Challenge unavailable.")
    return rows[0]
