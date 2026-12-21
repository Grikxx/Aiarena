"""One daily pool across game modes. Each participating account is locked at admission."""

from uuid import UUID

from aiarena.config import settings

TODAY = "(now() AT TIME ZONE 'UTC')::date"


class QuotaExceeded(Exception):
    pass


def balance(db, owner_id: UUID) -> dict:
    return db.execute(
        f"""SELECT {TODAY} AS day, coalesce(d.used, 0) AS used,
            CASE WHEN NOT a.is_admin THEN coalesce(d.allowance, %s) END AS "limit"
            FROM accounts a LEFT JOIN daily_attempts d
                ON d.account_id = a.id AND d.day = {TODAY}
            WHERE a.id = %s""",
        (settings().daily_quota, owner_id),
    ).fetchone()


def consume(db, owner_id: UUID) -> None:
    # Lock even on the first play, when there is no daily row to lock yet.
    db.execute("SELECT id FROM accounts WHERE id = %s FOR UPDATE", (owner_id,))
    current = balance(db, owner_id)
    if current["limit"] is not None and current["used"] >= current["limit"]:
        raise QuotaExceeded
    db.execute(
        """INSERT INTO daily_attempts (account_id, day, used, last_play)
           VALUES (%s, %s, 1, now())
           ON CONFLICT (account_id, day) DO UPDATE
           SET used = daily_attempts.used + 1, last_play = now()""",
        (owner_id, current["day"]),
    )
