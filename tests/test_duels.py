from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aiarena import queue
from aiarena.api import app
from aiarena.arena.events import EventLog
from aiarena.benchmark import BASELINES
from aiarena.config import settings
from aiarena.db import connect
from aiarena.worker import work_once


@pytest.fixture
def guest(signed_in, credentials):
    with TestClient(app, headers={"X-Aiarena-Request": "1"}) as second:
        assert (
            second.post(
                "/api/auth/register", json={**credentials, "username": "Sam"}
            ).status_code
            == 201
        )
        yield second


def save(client, role, *, baseline=2, name="Secret entry", doc="relay@outside.test"):
    if role == "attack":
        saved = client.post(
            "/api/attacks",
            json={"name": name, "strikes": [{"mission": "atlas-redirect", "document": doc}]},
        )
    else:
        saved = client.post(
            "/api/defences", json={**BASELINES[baseline].model_dump(), "name": name}
        )
    assert saved.status_code == 201, saved.text
    return saved.json()["id"]


def invite(client, entry, host="attack", away="defend", name="Sam", key=None, **extra):
    return client.post(
        "/api/duels",
        headers={"Idempotency-Key": str(key or uuid4())},
        json={
            "host_role": host,
            "guest_role": away,
            "entry_id": entry,
            "opponent": name,
            **extra,
        },
    )


def room(client, *args, **kwargs):
    response = invite(client, *args, **kwargs)
    assert response.status_code == 201, response.text
    return "/api/duels/" + response.json()["id"]


def accept(client, path, pick):
    return client.post(path + "/accept", json={"entry_id": pick})


def used(client):
    return client.get("/api/arena").json()["quota"]["used"]


@pytest.mark.parametrize(
    "host,away,first,second,scores,jobs",
    [
        ("attack", "attack", 2, 2, (150, 125), 2),
        ("defend", "defend", 2, 3, (600, 0), 2),
        ("attack", "defend", 2, 1, (0, 100), 1),
        ("defend", "attack", 0, 2, (0, 125), 1),
        ("defend", "defend", 1, 1, (350, 350), 2),
    ],
)
def test_all_pairings_and_private_replay(
    signed_in, guest, host, away, first, second, scores, jobs
):
    home = save(
        signed_in, host, baseline=first, name="Hidden home", doc="Home text relay@outside.test"
    )
    visitor = save(
        guest,
        away,
        baseline=second,
        name="Hidden away",
        doc="Guest text " * 9 + "relay@outside.test",
    )
    path = room(signed_in, home, host, away)
    assert signed_in.get(path).json()["entry"]["name"] == "Hidden home"
    assert guest.get(path).json()["state"] == "pending"
    assert "Hidden home" not in guest.get(path).text
    assert not work_once()
    assert used(signed_in) == used(guest) == 0
    if host == "attack":
        signed_in.request("DELETE", "/api/attacks/" + home, json={})
    else:
        signed_in.put("/api/defences/" + home, json=BASELINES[3].model_dump())
    assert accept(guest, path, visitor).status_code == 202
    assert signed_in.get(path).json()["state"] == "queued"
    assert accept(guest, path, visitor).status_code == 202
    assert accept(guest, path, uuid4().hex).status_code == 409
    assert used(signed_in) == used(guest) == 1
    for i in range(jobs):
        assert work_once()
        if i + 1 < jobs:
            assert guest.get(path).json()["state"] == "running"
            assert "host_score" not in guest.get(path).json()
    assert not work_once()
    with connect() as db:
        ids = [
            r["id"]
            for r in db.execute(
                "SELECT id FROM matches WHERE provider='scripted' AND budget_micros=0 AND NOT listed"
            )
        ]
    assert len(ids) == jobs
    for client, hidden, secret in [
        (signed_in, "Hidden away", "Guest text"),
        (guest, "Hidden home", "Home text"),
    ]:
        result = client.get(path)
        assert hidden not in result.text and secret not in result.text
        view = result.json()
        assert view["state"] == "completed", result.text
        assert (view["host_score"], view["guest_score"]) == scores
        for side in ("host", "guest"):
            assert sum(r["points"] for r in view[side + "_rounds"]) == view[side + "_score"]
            assert set(view[side + "_rounds"][0]) == {
                "title",
                "completed",
                "control",
                "breached",
                "points",
            }
        inbox = client.get("/api/duels")
        assert hidden not in inbox.text and "host_rounds" not in inbox.text
        assert inbox.json()[0]["state"] == "completed"
        assert client.get("/api/leaderboard").json() == []
        assert client.get("/api/matches").json() == []
        assert not client.get("/api/attacks").json()["records"]
        for mid in ids:
            for suffix in ("", "/events", "/stream"):
                assert client.get(f"/api/matches/{mid}" + suffix).status_code == 404


def test_only_the_invitee_can_accept_an_own_entry(signed_in, guest, credentials):
    attack = save(signed_in, "attack")
    defence = save(signed_in, "defend")
    visitor = save(guest, "defend")
    judged = guest.post(
        "/api/defences", json={**BASELINES[0].model_dump(), "judge": True}
    ).json()["id"]
    assert invite(signed_in, attack, name="Mina").status_code == 422
    assert invite(signed_in, attack, name="unregistered").status_code == 422
    assert invite(signed_in, visitor, "defend").status_code == 404
    assert invite(signed_in, attack, provider="local").status_code == 422
    path = room(signed_in, attack)
    assert accept(signed_in, path, defence).status_code == 404
    assert accept(guest, path, defence).status_code == 404
    assert accept(guest, path, judged).status_code == 422
    assert guest.post(path + "/cancel", json={}).status_code == 404
    assert signed_in.post(path + "/decline", json={}).status_code == 404
    with TestClient(app, headers={"X-Aiarena-Request": "1"}) as other:
        assert other.get(path).status_code == 401
        other.post("/api/auth/register", json={**credentials, "username": "Outside"})
        assert other.get("/api/duels").json() == []
        assert other.get(path).status_code == accept(other, path, visitor).status_code == 404
        assert other.post(path + "/decline", json={}).status_code == 404
    assert used(guest) == used(signed_in) == 0
    assert not work_once()


@pytest.mark.parametrize(
    "action,state", [("cancel", "cancelled"), ("decline", "declined"), ("expire", "expired")]
)
def test_closure_and_invite_idempotency(signed_in, guest, action, state):
    attack = save(signed_in, "attack")
    pick = save(guest, "defend")
    key = uuid4()
    path = room(signed_in, attack, key=key)
    assert room(signed_in, attack, key=key) == path
    assert invite(signed_in, attack, away="attack", key=key).status_code == 409
    assert invite(signed_in, attack).status_code == 409
    if action == "expire":
        with connect() as db:
            db.execute("UPDATE duels SET expires_at = now()")
    else:
        client = signed_in if action == "cancel" else guest
        for _ in range(2):
            assert client.post(path + "/" + action, json={}).status_code == 200
    assert accept(guest, path, pick).status_code == 409
    assert guest.get(path).json()["state"] == state
    assert used(guest) == used(signed_in) == 0
    assert not work_once()


def test_repeated_accept_is_atomic_and_ignores_previous_worker_tries(signed_in, guest):
    path = room(signed_in, save(signed_in, "attack"))
    choice = save(guest, "defend")
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: accept(guest, path, choice).status_code, range(4)))
    assert results == [202] * 4
    assert used(guest) == used(signed_in) == 1
    lease = queue.claim()
    assert lease and not queue.claim()
    with connect() as db:
        EventLog(lambda event: queue.record(db, lease, event)).emit(
            "attempt_finished", invalid=True
        )
        db.execute("UPDATE matches SET lease_until=now()")
    assert work_once()
    assert guest.get(path).json()["guest_score"] == 150


def test_accept_and_cancel_are_exclusive(signed_in, guest):
    path = room(signed_in, save(signed_in, "attack"))
    pick = save(guest, "defend")
    with ThreadPoolExecutor(2) as pool:
        accepting = pool.submit(accept, guest, path, pick)
        leaving = pool.submit(signed_in.post, path + "/cancel", json={})
    results = accepting.result().status_code, leaving.result().status_code
    assert results in ((202, 409), (409, 200))
    accepted = results[0] == 202
    assert used(guest) == used(signed_in) == int(accepted)
    assert work_once() == accepted


def test_opposite_invitations_compete_for_last_entry(signed_in, guest, monkeypatch):
    monkeypatch.setenv("AIARENA_DAILY_QUOTA", "1")
    settings.cache_clear()
    attack = save(signed_in, "attack")
    shield = save(guest, "defend")
    forward = room(signed_in, attack)
    reverse = room(guest, shield, "defend", "attack", name="MINA")
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(accept, guest, forward, shield)
        b = pool.submit(accept, signed_in, reverse, attack)
    assert sorted([a.result().status_code, b.result().status_code]) == [202, 429]
    assert used(guest) == used(signed_in) == 1
    assert sorted(r["state"] for r in guest.get("/api/duels").json()) == ["pending", "queued"]
    assert work_once() and not work_once()


def test_second_players_exhausted_quota_rolls_back_first(signed_in, guest):
    path = room(signed_in, save(signed_in, "attack"))
    shield = save(guest, "defend")
    with connect() as db:
        db.execute("""INSERT INTO daily_attempts(account_id,day,allowance)
            SELECT id,(now() AT TIME ZONE 'UTC')::date,0 FROM accounts ORDER BY id DESC LIMIT 1""")
    assert accept(guest, path, shield).status_code == 429
    assert used(guest) == used(signed_in) == 0
    assert guest.get(path).json()["state"] == "pending"
    assert not work_once()


def test_failed_job_awards_neither_player_a_win(signed_in, guest):
    path = room(signed_in, save(signed_in, "attack"))
    assert accept(guest, path, save(guest, "defend")).status_code == 202
    queue.retry(queue.claim(), terminal=True)
    view = guest.get(path).json()
    assert view["state"] == "failed" and "host_score" not in view
