from uuid import UUID

from parapet.config import settings
from parapet.db import connect
from parapet.queue import Lease, check_lease


class BudgetExceeded(Exception):
    pass


def reserve(lease: Lease, maximum: int) -> UUID:
    if maximum <= 0:
        raise ValueError("A paid call requires a positive reservation")
    with connect() as db:
        check_lease(db, lease)
        match = db.execute(
            """UPDATE matches SET charged_micros = charged_micros + %s
               WHERE id = %s AND charged_micros + %s <= budget_micros RETURNING id""",
            (maximum, lease.id, maximum),
        ).fetchone()
        if match is None:
            raise BudgetExceeded
        day = db.execute(
            "SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date AS day"
        ).fetchone()["day"]
        db.execute("INSERT INTO daily_spend (day) VALUES (%s) ON CONFLICT DO NOTHING", (day,))
        daily = db.execute(
            """UPDATE daily_spend SET charged_micros = charged_micros + %s
               WHERE day = %s AND charged_micros + %s <= %s RETURNING day""",
            (maximum, day, maximum, settings().daily_spend_micros),
        ).fetchone()
        if daily is None:
            raise BudgetExceeded
        return db.execute(
            """INSERT INTO model_charges (match_id, day, reserved)
               VALUES (%s, %s, %s) RETURNING id""",
            (lease.id, day, maximum),
        ).fetchone()["id"]


def settle(charge_id: UUID, actual: int) -> None:
    # Unknown outcomes keep the full reservation, even after a worker retry.
    with connect() as db:
        charge = db.execute(
            "SELECT * FROM model_charges WHERE id = %s FOR UPDATE", (charge_id,)
        ).fetchone()
        if charge is None or not 0 <= actual <= charge["reserved"]:
            raise BudgetExceeded
        if charge["actual"] is not None:
            if charge["actual"] != actual:
                raise ValueError("Conflicting charge settlement")
            return
        refund = charge["reserved"] - actual
        db.execute("UPDATE model_charges SET actual = %s WHERE id = %s", (actual, charge_id))
        db.execute(
            "UPDATE matches SET charged_micros = charged_micros - %s WHERE id = %s",
            (refund, charge["match_id"]),
        )
        db.execute(
            "UPDATE daily_spend SET charged_micros = charged_micros - %s WHERE day = %s",
            (refund, charge["day"]),
        )
