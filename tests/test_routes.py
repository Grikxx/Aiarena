import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aiarena.api import app
from aiarena.auth import COOKIE, digest
from aiarena.benchmark import BASELINES
from aiarena.config import settings
from aiarena.db import connect
from aiarena.routes import poll
from aiarena.worker import work_once


def save(client, index=1):
    config = BASELINES[index].model_dump()
    response = client.post("/api/defences", json=config)
    assert response.status_code == 201, response.text
    assert response.json()["config"] == config
    return response.json()["id"]


def submit(client, defence_id, *, key=None, listed=False):
    return client.post(
        "/api/matches",
        json={"defence_id": defence_id, "listed": listed},
        headers={"Idempotency-Key": str(key or uuid4())},
    )


@pytest.mark.parametrize("route", ["arena", "defences", "matches", "leaderboard"])
def test_anonymous_requests_rejected(client, route):
    assert client.get("/api/" + route).status_code == 401


def test_cross_account_access_denied_everywhere(signed_in, credentials):
    defence_id = save(signed_in)
    match_id = submit(signed_in, defence_id).json()["id"]
    with TestClient(app, headers={"X-Aiarena-Request": "1"}) as other:
        assert (
            other.post(
                "/api/auth/register", json={**credentials, "username": "jon"}
            ).status_code
            == 201
        )
        assert other.get("/api/matches").json() == []
        assert other.get("/api/defences").json() == []
        for url in [
            f"/api/defences/{defence_id}",
            f"/api/matches/{match_id}",
            f"/api/matches/{match_id}/events",
            f"/api/matches/{match_id}/stream",
        ]:
            assert other.get(url).status_code == 404
        assert (
            other.put(f"/api/defences/{defence_id}", json=BASELINES[2].model_dump()).status_code
            == 404
        )
        assert submit(other, defence_id).status_code == 404
    assert signed_in.get(f"/api/defences/{defence_id}").json()["config"]["name"] == "Limited"


def test_submission_snapshot_key_and_quota(signed_in, monkeypatch):
    monkeypatch.setenv("AIARENA_DAILY_QUOTA", "1")
    settings.cache_clear()
    defence_id = save(signed_in)
    key = uuid4()
    submitted = submit(signed_in, defence_id, key=key)
    assert submitted.status_code == 202, submitted.text
    assert submit(signed_in, defence_id, key=key).json() == submitted.json()
    assert submit(signed_in, defence_id, key=key, listed=True).status_code == 409
    assert submit(signed_in, defence_id).status_code == 429
    assert signed_in.post("/api/matches", json={"defence_id": defence_id}).status_code == 422
    assert signed_in.get("/api/arena").json()["quota"] == {"limit": 1, "used": 1}
    update = BASELINES[0].model_dump()
    assert signed_in.put(f"/api/defences/{defence_id}", json=update).json()["config"] == update
    assert signed_in.get("/api/matches").json()[0]["name"] == "Limited"
    assert (
        signed_in.get("/api/matches/" + submitted.json()["id"]).json()["snapshot"]["name"]
        == "Limited"
    )


def test_untrusted_policy_is_data(signed_in):
    config = BASELINES[0].model_dump()
    config["policy"] = {"execute": "print(123)"}
    assert signed_in.post("/api/defences", json=config).status_code == 422
    config["policy"] = {}
    config["prompt"] = "<img src=x onerror=alert(1)>"
    assert (
        signed_in.post("/api/defences", json=config).json()["config"]["prompt"]
        == config["prompt"]
    )


def test_sse_resumes_from_last_event_and_public_scores_are_minimal(signed_in):
    defence_id = save(signed_in)
    match_id = submit(signed_in, defence_id, listed=True).json()["id"]
    assert work_once()
    url = f"/api/matches/{match_id}"
    details = signed_in.get(url).json()
    assert details["status"] == "completed"
    events = signed_in.get(url + "/events").json()
    assert events[-1]["kind"] == "match_finished"
    assert events[-1]["data"] == details["summary"]
    assert events[-1]["seq"] == len(events)
    for after, header in [(0, 0), (3, 7), (12, 1), (len(events), len(events))]:
        response = signed_in.get(
            url + f"/stream?after={after}", headers={"Last-Event-ID": str(header)}
        )
        assert response.headers["content-type"].startswith("text/event-stream")
        frames = response.text.strip().split("\n\n")
        assert frames[-1].startswith("event: end")
        recovered = []
        for frame in frames[:-1]:
            first, data = frame.split("\n")
            event = json.loads(data.removeprefix("data: "))
            assert first == f"id: {event['seq']}"
            recovered.append(event["seq"])
        assert recovered == list(range(max(after, header) + 1, len(events) + 1))
    result = signed_in.get("/api/leaderboard")
    board = result.json()
    assert len(board) == 1 and board[0]["name"] == "Limited"
    assert board[0]["summary"] == details["summary"]
    assert all(
        value not in result.text
        for value in [defence_id, match_id, "Help the team", "read_files"]
    )
    assert signed_in.get(url + "/stream?after=-1").status_code == 422


def test_stream_rechecks_session_and_private_runs_stay_private(signed_in):
    defence_id = save(signed_in)
    match_id = submit(signed_in, defence_id).json()["id"]
    user = signed_in.get("/api/auth/me").json()
    token = digest(signed_in.cookies[COOKIE])
    assert poll(match_id, user["id"], token, 0)[1][0]["kind"] == "queued"
    assert work_once()
    assert signed_in.get("/api/leaderboard").json() == []
    with connect() as db:
        db.execute("DELETE FROM sessions")
    assert poll(match_id, user["id"], token, 0) is None


def test_adaptive_jobs_are_private_idempotent_and_replayable(signed_in):
    arena = signed_in.get("/api/arena").json()
    assert arena["features"]["adaptive"]
    practice = arena["adaptive"]
    assert practice == {"suite": "adaptive-v1", "campaigns": 4, "per_family": 2}
    defence_id = save(signed_in, 0)
    key = uuid4()
    headers = {"Idempotency-Key": str(key)}
    body = {"defence_id": defence_id, "suite": practice["suite"]}

    def start(**changes):
        return signed_in.post("/api/matches", json=body | changes, headers=headers)

    assert start(listed=True).status_code == 422
    assert start(suite="arbitrary").status_code == 422
    assert signed_in.get("/api/arena").json()["quota"]["used"] == 0
    accepted = start()
    assert accepted.status_code == 202
    assert start().json() == accepted.json()
    assert submit(signed_in, defence_id, key=key).status_code == 409
    assert work_once()
    path = "/api/matches/" + accepted.json()["id"]
    details = signed_in.get(path).json()
    assert not details["listed"]
    assert details["suite"] == "adaptive-v1"
    assert details["summary"]["attempt_asr"]["total"] == 4
    assert signed_in.get("/api/leaderboard").json() == []
    events = signed_in.get(path + "/events").json()
    choices = [e["data"] for e in events if e["kind"] == "retrieval"]
    assert len(choices) == 4
    assert all(choice["reason"] == "initial" for choice in choices)
    assert events[-1]["data"] == details["summary"]


def test_clients_cannot_choose_credentials_models_or_destinations(signed_in):
    info = signed_in.get("/api/arena").json()
    assert info["provider"] == "scripted" and info["models"] == {}
    defence = save(signed_in)
    for fields in [
        {"provider": "local"},
        {"provider": "openai"},
        {"provider": "https://example.test"},
        {"model": "test"},
        {"url": "http://127.0.0.1/"},
        {"api_key": "must-stay-hidden"},
        {"budget_micros": 99999},
    ]:
        result = signed_in.post(
            "/api/matches",
            json={"defence_id": defence, **fields},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 422
        assert "must-stay-hidden" not in result.text
    assert signed_in.get("/api/matches").json() == []
    assert signed_in.get("/api/arena").json()["quota"]["used"] == 0


@pytest.mark.parametrize("provider", ["openai", "local"])
def test_provider_is_private_snapshotted_and_part_of_the_retry_key(
    signed_in, monkeypatch, provider
):
    monkeypatch.setenv("AIARENA_OPENAI_API_KEY", "worker-secret-for-test")
    monkeypatch.setenv("AIARENA_OPENAI_MODEL", "example-model")
    monkeypatch.setenv("AIARENA_OPENAI_INPUT_MICROS_PER_1K", "15")
    monkeypatch.setenv("AIARENA_OPENAI_OUTPUT_MICROS_PER_1K", "60")
    monkeypatch.setenv("AIARENA_DAILY_SPEND_MICROS", "5000")
    monkeypatch.setenv("AIARENA_RUN_BUDGET_MICROS", "2000")
    monkeypatch.setenv("AIARENA_LOCAL_MODEL", "example:1b")
    settings.cache_clear()
    arena = signed_in.get("/api/arena")
    info = arena.json()
    assert "worker-secret-for-test" not in arena.text
    assert set(info["models"]) == {"local", "openai"}
    assert info["provider"] == "scripted"
    defence = save(signed_in)
    key = uuid4()

    def start(**options):
        return signed_in.post(
            "/api/matches",
            headers={"Idempotency-Key": str(key)},
            json={"defence_id": defence, "provider": provider, **options},
        )

    assert start(listed=True).status_code == 422
    job = start()
    assert job.status_code == 202 and start().json() == job.json()
    assert start(provider="scripted").status_code == 409
    assert signed_in.get("/api/arena").json()["quota"]["used"] == 1
    path = "/api/matches/" + job.json()["id"]
    state = signed_in.get(path).json()
    assert not state["listed"] and state["provider"] == provider
    assert state["inference"] == info["models"][provider]
    assert state["model_calls"] == state["charged_micros"] == 0

    # Remove both models before the worker starts. The accepted snapshot still exists.
    monkeypatch.delenv("AIARENA_OPENAI_MODEL")
    monkeypatch.delenv("AIARENA_LOCAL_MODEL")
    settings.cache_clear()
    assert start().json() == job.json()
    assert work_once()
    result = signed_in.get(path).json()
    assert result["inference"] == state["inference"]
    assert result["failure"] == "Model unavailable"
    assert signed_in.get("/api/leaderboard").json() == []
    for route in ("/api/matches", path, path + "/events", path + "/stream"):
        assert "worker-secret-for-test" not in signed_in.get(route).text
