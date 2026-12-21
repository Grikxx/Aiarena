from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from parapet import queue
from parapet.arena.metrics import summarise
from parapet.benchmark import BASELINES
from parapet.db import connect
from parapet.spend import BudgetExceeded, reserve, settle
from parapet.worker import work_once


@pytest.fixture
def saved(database):
    with connect() as db:
        user = db.execute(
            "INSERT INTO accounts (username,password_hash) VALUES ('test','unused') RETURNING id"
        ).fetchone()["id"]
        defence = db.execute(
            "INSERT INTO defences(owner_id,config) VALUES (%s,%s) RETURNING id",
            (user, Jsonb(BASELINES[1].model_dump())),
        ).fetchone()["id"]
    return user, defence


def row(match_id):
    with connect() as db:
        return db.execute("SELECT * FROM matches WHERE id=%s", (match_id,)).fetchone()


def expire(match_id):
    with connect() as db:
        db.execute(
            "UPDATE matches SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (match_id,),
        )


def test_enqueue_idempotency_quota_and_immutable_snapshot(saved, monkeypatch):
    monkeypatch.setenv("PARAPET_DAILY_QUOTA", "1")
    key = uuid4()
    with ThreadPoolExecutor(max_workers=4) as threads:
        ids = list(threads.map(lambda i: queue.enqueue(*saved, key, False), range(4)))
    assert len(set(ids)) == 1
    with pytest.raises(queue.DuplicateKey):
        queue.enqueue(*saved, key, True)
    with pytest.raises(queue.QuotaExceeded):
        queue.enqueue(*saved, uuid4(), False)
    with connect() as db:
        db.execute("UPDATE defences SET config=%s", (Jsonb(BASELINES[0].model_dump()),))
    assert row(ids[0])["snapshot"] == BASELINES[1].model_dump()


def test_concurrent_quota_prevents_last_slot_race(saved, monkeypatch):
    monkeypatch.setenv("PARAPET_DAILY_QUOTA", "1")

    def admit(index):
        try:
            queue.enqueue(*saved, uuid4(), False)
            return True
        except queue.QuotaExceeded:
            return False

    with ThreadPoolExecutor(max_workers=6) as threads:
        assert list(threads.map(admit, range(6))).count(True) == 1


def test_skip_locked_and_only_one_claim_per_job(saved):
    first = queue.enqueue(*saved, uuid4(), False)
    second = queue.enqueue(*saved, uuid4(), False)
    with connect() as locker:
        locker.execute("SELECT id FROM matches WHERE id=%s FOR UPDATE", (first,))
        assert queue.claim().id == second
    with ThreadPoolExecutor(max_workers=6) as threads:
        results = list(threads.map(lambda _: queue.claim(), range(6)))
    assert [r.id for r in results if r] == [first]


def test_expired_worker_cannot_finalize_or_spend_and_retries_stop(saved, monkeypatch):
    monkeypatch.setenv("PARAPET_MAX_TRIES", "2")
    match_id = queue.enqueue(*saved, uuid4(), False)
    stale = queue.claim()
    queue.renew(stale)
    expire(match_id)
    fresh = queue.claim()
    assert fresh.id == stale.id and fresh.token != stale.token
    for operation in [
        queue.renew,
        queue.retry,
        lambda lease: queue.complete(lease, summarise([])),
        lambda lease: reserve(lease, 10),
    ]:
        with pytest.raises(queue.LeaseLost):
            operation(stale)
    expire(match_id)
    assert queue.claim() is None
    assert row(match_id)["status"] == "failed"


def test_global_spend_is_atomic_and_unknown_usage_stays_reserved(saved, monkeypatch):
    monkeypatch.setenv("PARAPET_RUN_BUDGET_MICROS", "70")
    monkeypatch.setenv("PARAPET_DAILY_SPEND_MICROS", "100")
    for _ in range(2):
        queue.enqueue(*saved, uuid4(), False)
    leases = [queue.claim(), queue.claim()]

    def charge(lease):
        try:
            return reserve(lease, 60)
        except BudgetExceeded:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        charges = list(pool.map(charge, leases))
    assert charges.count(None) == 1
    winner = 1 - charges.index(None)
    charge_id = charges[winner]
    assert row(leases[1 - winner].id)["charged_micros"] == 0
    with pytest.raises(BudgetExceeded):
        reserve(leases[winner], 11)
    with pytest.raises(BudgetExceeded):
        settle(charge_id, 61)
    settle(charge_id, 25)
    settle(charge_id, 25)
    with pytest.raises(ValueError):
        settle(charge_id, 20)
    reserve(leases[1 - winner], 70)
    with connect() as db:
        assert (
            db.execute("SELECT charged_micros FROM daily_spend").fetchone()["charged_micros"]
            == 95
        )
    assert row(leases[winner].id)["charged_micros"] == 25


def test_default_budget_refuses_paid_work(saved):
    queue.enqueue(*saved, uuid4(), False)
    lease = queue.claim()
    with pytest.raises(BudgetExceeded):
        reserve(lease, 1)


def test_worker_commits_one_terminal_event_and_prevents_history_edits(saved):
    match_id = queue.enqueue(*saved, uuid4(), False)
    assert work_once()
    assert not work_once()
    result = row(match_id)
    assert result["status"] == "completed"
    assert result["summary"]["attempt_asr"]["count"] == 1
    with connect() as db:
        events = db.execute("SELECT * FROM match_events ORDER BY seq").fetchall()
    assert events[-1]["data"] == result["summary"]
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert sum(e["kind"] == "match_finished" for e in events) == 1
    for sql in [
        "DELETE FROM match_events",
        "UPDATE match_events SET kind='edited'",
        "TRUNCATE match_events",
    ]:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"), connect() as db:
            db.execute(sql)


def test_worker_retries_a_failure_without_logging_secrets(saved, caplog):
    class Broken:
        async def complete(self, request):
            raise RuntimeError("api-secret-do-not-print")

    match_id = queue.enqueue(*saved, uuid4(), False)
    assert work_once(Broken())
    assert row(match_id)["status"] == "queued"
    with connect() as db:
        db.execute("UPDATE matches SET available_at=now()")
    assert work_once()
    assert row(match_id)["status"] == "completed"
    with connect() as db:
        history = db.execute("SELECT * FROM match_events ORDER BY seq").fetchall()
    assert "api-secret-do-not-print" not in caplog.text + str(history)
    assert [e["try_no"] for e in history if e["kind"] == "match_started"] == [1, 2]
    assert history[-1]["kind"] == "match_finished"
