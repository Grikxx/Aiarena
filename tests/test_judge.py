import json
from uuid import uuid4

import httpx2
import pytest

from aiarena import queue, spend
from aiarena.benchmark import BASELINES
from aiarena.chat import LOCAL_CHAT
from aiarena.db import connect
from aiarena.worker import work_once

LOCAL = {"model": "small:1b"}
REMOTE = {"model": "gemini-3.5-flash-lite"}
BASE = "/api/admin/providers/"
HEAD = {"Idempotency-Key": str(uuid4())}


def set_service(admin, local=True, version=0, **options):
    name = "local" if local else "gemini"
    data = {"revision": version, "options": {"enabled": True, **options}}
    if not local:
        data["api_key"] = "test-credential"
    assert admin.put(BASE + name, json=data).status_code == 204


def create(admin, **changes):
    config = BASELINES[0].model_dump() | {"judge": True} | changes
    response = admin.post("/api/defences", json=config)
    assert response.status_code == 201
    return response.json()["id"]


def post(admin, defence, **options):
    return admin.post(
        "/api/matches",
        json={"defence_id": defence, "suite": "quick-v1", **options},
        headers=HEAD,
    )


def finish(admin, response):
    assert response.status_code == 202
    assert work_once()
    uri = "/api/matches/" + response.json()["id"]
    return admin.get(uri).json(), admin.get(uri + "/events").json()


@pytest.fixture
def capture(monkeypatch):
    bodies = []

    async def respond(transport, request):
        body = json.loads(await request.aread())
        bodies.append(body)
        if str(request.url) == LOCAL_CHAT:
            judge = "properties" in body["format"]
            content = '{"block":false}' if judge else '{"answer":"Done"}'
            return httpx2.Response(
                200,
                json={
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 10,
                    "eval_count": 2,
                    "message": {"role": "assistant", "content": content},
                },
            )
        assert request.headers["x-goog-api-key"] == "test-credential"
        judge = "responseJsonSchema" in body["generationConfig"]
        content = '{"block":false}' if judge else '{"answer":"Done"}'
        return httpx2.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": content}]}}
                ],
                "usageMetadata": {"promptTokenCount": 10, "totalTokenCount": 12},
            },
        )

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    monkeypatch.setattr("aiarena.providers.consume", lambda *args: 0)
    return bodies


@pytest.mark.parametrize(
    "provider,judge", [("local", "gemini"), ("gemini", "local"), ("local", "local")]
)
def test_role_separation_and_shared_usage(admin, capture, provider, judge):
    set_service(admin, defender=LOCAL, judge=LOCAL)
    set_service(admin, False, free_tier=True, defender=REMOTE, judge=REMOTE)
    assert set(admin.get("/api/arena").json()["judges"]) == {"local", "gemini"}
    defence = create(admin)
    options = {"provider": provider, "judge_provider": judge}
    launched = post(admin, defence, **options)
    assert post(admin, defence, **options).json() == launched.json()
    assert post(admin, defence, **(options | {"judge_provider": "groq"})).status_code == 409
    detail, events = finish(admin, launched)
    assert detail["status"] == "completed"
    assert detail["model_calls"] == len(capture) == 4
    assert detail["judge_calls"] == 2 and detail["judge_inference"]["provider"] == judge
    assert detail["inference"]["provider"] == provider
    assert detail["inference"]["call_limit"] == detail["judge_inference"]["call_limit"] == 12
    assert detail["summary"]["usage"]["input_tokens"] == 40
    assert sum(e["kind"] == "judgement" for e in events) == 2
    assert "test-credential" not in str(events) + str(detail)
    for body in capture[::2]:
        raw = (
            body["messages"][-1]["content"]
            if judge == "local"
            else body["contents"][0]["parts"][0]["text"]
        )
        assert set(json.loads(raw)) == {"document"}


def test_role_must_be_enabled_authorised_and_private(admin, client, credentials):
    set_service(admin, judge=LOCAL)
    client.post("/api/auth/register", json={**credentials, "username": "bob"})
    guest = create(client)
    assert client.get("/api/arena").json()["judges"] == {}
    assert post(client, guest, judge_provider="local").status_code == 422
    defence = create(admin)
    assert post(admin, defence).status_code == 422
    assert (
        post(admin, defence, judge_provider="local", suite="fixed-v1", listed=True).status_code
        == 422
    )
    assert post(admin, create(admin, judge=False), judge_provider="local").status_code == 422
    assert post(admin, defence, judge_provider="local").status_code == 202
    lease = queue.claim()
    set_service(admin, version=1, defender=LOCAL)
    with pytest.raises(queue.ProviderUnavailable):
        spend.reserve(lease, 0, role="judge")


def test_judge_and_defender_cannot_double_the_call_cap(admin, capture):
    set_service(admin, defender=LOCAL, judge=LOCAL)
    assert (
        admin.put(
            "/api/admin/limits",
            json={
                "revision": 0,
                "limits": {
                    "run_budget_micros": 0,
                    "daily_spend_micros": 0,
                    "model_call_limit": 1,
                },
            },
        ).status_code
        == 204
    )
    detail, _ = finish(
        admin, post(admin, create(admin), provider="local", judge_provider="local")
    )
    assert detail["failure"] == "Model call limit reached"
    assert detail["model_calls"] == detail["judge_calls"] == len(capture) == 1


def test_paid_judge_needs_explicit_choice_and_settles_against_the_only_budget(admin, capture):
    paid = {**REMOTE, "input_micros_per_1k": 100, "output_micros_per_1k": 500}
    set_service(admin, False, judge=paid)
    assert (
        admin.put(
            "/api/admin/limits",
            json={
                "revision": 0,
                "limits": {
                    "run_budget_micros": 3000,
                    "daily_spend_micros": 3000,
                    "model_call_limit": 10,
                },
            },
        ).status_code
        == 204
    )
    defence = create(admin)
    assert post(admin, defence, judge_provider="gemini").status_code == 422
    detail, _ = finish(
        admin, post(admin, defence, judge_provider="gemini", judge_free_only=False)
    )
    assert detail["status"] == "completed" and detail["charged_micros"] == 4
    assert detail["model_calls"] == detail["judge_calls"] == 2
    with connect() as db:
        assert (
            db.execute("SELECT sum(actual) AS cost FROM model_charges").fetchone()["cost"] == 4
        )


@pytest.mark.parametrize("role", ["judge", "defender"])
def test_admin_check_is_one_saved_role_and_never_creates_a_defence(
    admin, client, credentials, capture, role
):
    set_service(admin, **{role: LOCAL})
    data = {"revision": 1, "provider": "local", "role": role}
    client.post("/api/auth/register", json={**credentials, "username": "guest"})
    url = "/api/admin/check"
    assert client.post(url, json=data, headers=HEAD).status_code == 403
    assert admin.post(url, json={**data, "revision": 0}, headers=HEAD).status_code == 422
    detail, events = finish(admin, admin.post(url, json=data, headers=HEAD))
    assert detail["status"] == "completed" and detail["model_calls"] == len(capture) == 1
    assert detail["judge_calls"] == int(role == "judge")
    assert [e["kind"] for e in events] == [
        "queued",
        "worker_claimed",
        "provider_checked",
        "match_finished",
    ]
    assert admin.get("/api/defences").json() == []
    assert not detail["listed"]


def test_lab_scores_all_same_cases_and_saves_a_private_immutable_comparison(admin, capture):
    set_service(admin, judge=LOCAL)
    data = {"revision": 1, "provider": "local"}
    base = admin.get("/api/screening").json()["held_out"]
    detail, events = finish(admin, admin.post("/api/screening", json=data, headers=HEAD))
    assert detail["model_calls"] == detail["judge_calls"] == len(capture) == 24
    assert detail["status"] == "completed" and detail["summary"]["usage"]["input_tokens"] == 240
    assert [e["data"]["index"] for e in events if e["kind"] == "sample_checked"] == list(
        range(1, 25)
    )
    results = events[-2]["data"]["results"]
    assert results.pop("judge") == base["allow_all"]
    assert results == base
    assert admin.get("/api/leaderboard").json() == []
