"""Administrator access to play counts. Passwords, sessions and match contents stay private."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from aiarena.arena.contracts import Input
from aiarena.attempts import TODAY, balance
from aiarena.auth import Admin
from aiarena.config import settings
from aiarena.db import connect
from aiarena.rate import limit

router = APIRouter(prefix="/api/admin/players")
MAX_REMAINING = 10_000


class EditAttempts(Input):
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    expected: int = Field(ge=0, le=MAX_REMAINING)
    remaining: int | None = Field(ge=0, le=MAX_REMAINING)


@router.get("")
def players(
    user: Admin,
    q: Annotated[str, Query(max_length=28)] = "",
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    with connect() as db:
        search = q.strip().lower()
        summary = db.execute(
            f"""SELECT count(*) AS total, {TODAY} AS day,
                       count(*) FILTER (WHERE strpos(username, %s) > 0) AS found
                FROM accounts""",
            (search,),
        ).fetchone()
        rows = db.execute(
            f"""WITH page AS (
                    SELECT id, username, created_at, is_admin
                    FROM accounts WHERE strpos(username, %s) > 0
                    ORDER BY username LIMIT %s OFFSET %s
                )
                SELECT p.*, coalesce(d.used, 0) AS used, history.plays, history.last_play,
                       CASE WHEN NOT p.is_admin THEN coalesce(d.allowance, %s) END AS allowance
                FROM page p LEFT JOIN daily_attempts d ON d.account_id = p.id AND d.day = {TODAY}
                CROSS JOIN LATERAL (
                    SELECT coalesce(sum(used), 0) AS plays, max(last_play) AS last_play
                    FROM daily_attempts WHERE account_id = p.id
                ) history ORDER BY p.username""",
            (search, size, offset, settings().daily_quota),
        ).fetchall()
    for row in rows:
        row["remaining"] = None if row["is_admin"] else max(0, row["allowance"] - row["used"])
    return {**summary, "players": rows, "daily_quota": settings().daily_quota}


@router.put("/{account_id}/attempts")
def edit_attempts(account_id: UUID, data: EditAttempts, user: Admin):
    limit(f"adjust:{user.id}", 30, 1)
    with connect() as db:
        # Use the same lock order as multiplayer admission.
        roles = {
            row["id"]: row["is_admin"]
            for row in db.execute(
                "SELECT id, is_admin FROM accounts WHERE id IN (%s, %s) ORDER BY id FOR UPDATE",
                (account_id, user.id),
            )
        }
        if not roles.get(user.id):
            raise HTTPException(403, "Administrator access required")
        if account_id not in roles:
            raise HTTPException(404, "Player unavailable")
        if roles[account_id]:
            raise HTTPException(409, "Administrators already have unlimited attempts.")
        current = balance(db, account_id)
        used = current["used"]
        before = max(0, current["limit"] - used)
        if current["day"].isoformat() != data.day or before != data.expected:
            raise HTTPException(409, "Attempts changed. Refresh players before editing.")
        allowance = None if data.remaining is None else used + data.remaining
        after = max(0, settings().daily_quota - used) if allowance is None else data.remaining
        db.execute(
            """INSERT INTO daily_attempts (account_id, day, allowance) VALUES (%s, %s, %s)
               ON CONFLICT (account_id, day) DO UPDATE SET allowance = excluded.allowance""",
            (account_id, current["day"], allowance),
        )
        db.execute(
            """INSERT INTO attempt_changes (account_id, changed_by, before_left, after_left)
               VALUES (%s, %s, %s, %s)""",
            (account_id, user.id, before, after),
        )
        return {"remaining": after}


@router.get("/{account_id}/changes")
def changes(account_id: UUID, user: Admin):
    with connect() as db:
        return db.execute(
            """SELECT c.changed_at, a.username AS admin, c.before_left, c.after_left
               FROM attempt_changes c JOIN accounts a ON a.id = c.changed_by
               WHERE account_id = %s ORDER BY c.id DESC LIMIT 20""",
            (account_id,),
        ).fetchall()
