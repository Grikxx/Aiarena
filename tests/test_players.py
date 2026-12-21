from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from aiarena import queue, spend
from aiarena.benchmark import BASELINES
from aiarena.config import settings
from aiarena.db import connect

PATH = "/api/admin/players"
PROVIDER = "/api/admin/providers/local"
ROLES = {"enabled": True, "defender": {"model": "tiny:1b"}, "judge": {"model": "tiny:1b"}}


def register(client, credentials, username="Guest"):
    response = client.post("/api/auth/register", json={**credentials, "username": username})
    assert response.status_code == 201
    return response.json()["id"]


def submit(client, **options):
    defence = client.post("/api/defences", json=BASELINES[1].model_dump()).json()["id"]
    return client.post(
        "/api/matches",
        json={"defence_id": defence, **options},
        headers={"Idempotency-Key": str(uuid4())},
    )


def test_directory_is_private_searchable_and_paginated(admin, client, credentials):
    assert client.get(PATH).status_code == 401
    uid = register(client, credentials)
    assert client.get(PATH).status_code == 403
    assert client.get(f"{PATH}/{uid}/changes").status_code == 403
    directory = admin.get(PATH + "?size=1").json()
    assert directory["total"] == directory["found"] == 2
    (row,) = directory["players"]
    assert row["id"] == uid and row["remaining"] == settings().daily_quota
    assert set(row) == {
        "id",
        "username",
        "created_at",
        "is_admin",
        "used",
        "plays",
        "last_play",
        "allowance",
        "remaining",
    }
    (tester,) = admin.get(PATH + "?size=1&offset=1").json()["players"]
    assert tester["is_admin"] and tester["remaining"] is None
    assert admin.get(PATH + "?q=UeS").json()["players"] == [row]
    assert admin.get(PATH + "?q=%25").json()["found"] == 0


def test_unlimited_is_a_role_not_a_name(admin, client, credentials, monkeypatch):
    register(client, credentials, "grikxx")
    monkeypatch.setenv("AIARENA_DAILY_QUOTA", "0")
    settings.cache_clear()
    assert submit(client).status_code == 429
    for _ in range(3):
        assert submit(admin).status_code == 202
    assert admin.get("/api/arena").json()["quota"] == {"used": 3, "limit": None}
    assert client.get("/api/arena").json()["quota"] == {"used": 0, "limit": 0}


def test_attempt_edits_audit_stale_balances_and_reset(admin, client, credentials):
    uid = register(client, credentials)
    tester = admin.get("/api/auth/me").json()["id"]
    path = f"{PATH}/{uid}/attempts"
    day = admin.get(PATH).json()["day"]
    body = {"day": day, "expected": 30, "remaining": 1}
    assert client.put(path, json=body).status_code == 403
    assert admin.put(f"{PATH}/{tester}/attempts", json=body).status_code == 409
    assert admin.put(path, json=body | {"remaining": -1}).status_code == 422
    assert admin.put(path, json=body | {"day": "1999-01-01"}).status_code == 409
    assert admin.put(path, json=body).json() == {"remaining": 1}
    assert admin.put(path, json=body).status_code == 409
    assert submit(client).status_code == 202
    assert submit(client).status_code == 429
    assert admin.put(path, json=body | {"expected": 0, "remaining": 50}).json() == {
        "remaining": 50
    }
    assert submit(client).status_code == 202
    assert admin.put(path, json=body | {"expected": 49, "remaining": None}).json() == {
        "remaining": 28
    }
    (record,) = admin.get(PATH + "?q=guest").json()["players"]
    assert record["plays"] == record["used"] == 2 and record["last_play"] is not None
    assert record["remaining"] == 28
    changes = admin.get(f"{PATH}/{uid}/changes").json()
    assert [(r["admin"], r["before_left"], r["after_left"]) for r in changes] == [
        ("mina", 49, 28),
        ("mina", 0, 50),
        ("mina", 30, 1),
    ]
    with connect() as db:
        db.execute("UPDATE daily_attempts SET allowance=2, day=day-1")
    assert client.get("/api/arena").json()["quota"] == {"used": 0, "limit": 30}


def test_two_admin_tabs_cannot_overwrite_each_other(admin, client, credentials):
    uid = register(client, credentials)
    day = admin.get(PATH).json()["day"]

    def change(count):
        return admin.put(
            f"{PATH}/{uid}/attempts", json={"day": day, "expected": 30, "remaining": count}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(change, [7, 8])) == [200, 409]
    assert len(admin.get(f"{PATH}/{uid}/changes").json()) == 1


def test_share_with_selected_accounts_only_and_revoke_at_dispatch(admin, client, credentials):
    register(client, credentials)
    edit = {"revision": 0, "options": ROLES | {"shared_with": ["guest"]}}
    for invalid in [["missing"], ["guest", "guest"], ["Guest"]]:
        bad = {"revision": 0, "options": ROLES | {"shared_with": invalid}}
        assert admin.put(PROVIDER, json=bad).status_code == 422
    assert admin.put(PROVIDER, json=edit).status_code == 204
    assert "local" in client.get("/api/arena").json()["models"]
    assert "shared_with" not in client.get("/api/arena").text
    assert submit(client, provider="local").status_code == 202
    lease = queue.claim()
    spend.reserve(lease, 0)
    register(client, credentials, "Other")
    assert not client.get("/api/arena").json()["models"]
    assert submit(client, provider="local").status_code == 422
    assert admin.put(PROVIDER, json={"revision": 1, "options": ROLES}).status_code == 204
    with pytest.raises(queue.ProviderUnavailable):
        spend.reserve(lease, 0)
