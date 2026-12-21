from uuid import UUID

from aiarena.catalog import Role, catalog
from aiarena.db import connect
from aiarena.queue import Lease, ProviderUnavailable, check_lease


class BudgetExceeded(Exception):
    pass


class CallLimitExceeded(Exception):
    pass


def reserve(lease: Lease, maximum: int, *, role: Role = "defender") -> UUID | None:
    spec = lease.spec(role)
    if role == "judge" and spec is None:
        raise ProviderUnavailable
    if spec and maximum != spec.maximum:
        raise ValueError("Reservation does not match the saved tariff")
    if maximum <= 0 and (not spec or not (spec.provider == "local" or spec.free_tier)):
        raise ValueError("A paid call requires a positive reservation")
    with connect() as db:
        check_lease(db, lease)
        owner = db.execute(
            """SELECT a.is_admin, a.username FROM matches m JOIN accounts a ON m.owner_id = a.id
               WHERE m.id = %s FOR SHARE OF a""",
            (lease.id,),
        ).fetchone()
        menu = catalog(db, lock=True)
        limits = menu.limits
        if spec:
            current = menu.available(
                role, admin=owner["is_admin"], username=owner["username"]
            ).get(spec.provider)
            if current != spec.model_copy(update={"call_limit": limits.model_call_limit}):
                raise ProviderUnavailable
            call = db.execute(
                """UPDATE matches SET model_calls = model_calls + 1, judge_calls=judge_calls + %s
                   WHERE id = %s AND model_calls < %s RETURNING id""",
                (int(role == "judge"), lease.id, min(spec.call_limit, limits.model_call_limit)),
            ).fetchone()
            if call is None:
                raise CallLimitExceeded
            if not maximum:
                return None
        match = db.execute(
            """UPDATE matches SET charged_micros = charged_micros + %s
               WHERE id = %s AND charged_micros + %s <= least(budget_micros, %s) RETURNING id""",
            (maximum, lease.id, maximum, limits.run_budget_micros),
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
            (maximum, day, maximum, limits.daily_spend_micros),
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
