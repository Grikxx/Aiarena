import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx2
import pytest

from aiarena import queue, spend, vault
from aiarena.admin import set_admin
from aiarena.benchmark import BASELINES
from aiarena.chat import ENDPOINTS
from aiarena.db import connect
from aiarena.worker import work_once

KEY = "fictional-test-key"
CLOUD = {"openai", "gemini", "anthropic", "groq", "openrouter"}
TERMS = {"model": "example-model", "input_micros_per_1k": 125, "output_micros_per_1k": 750}
OPTIONS = {"enabled": True, "defender": TERMS}
LIMITS = {"run_budget_micros": 5000, "daily_spend_micros": 20000, "model_call_limit": 30}
PATH = "/api/admin/providers/"


def update(admin, provider="gemini", version=0, **values):
    response = admin.put(
        PATH + provider,
        json={"revision": version, "options": OPTIONS, "api_key": KEY, **values},
    )
    assert response.status_code == 204, response.text
    assert not response.content


def limits(admin, revision=0, **changes):
    body = {"revision": revision, "limits": {**LIMITS, **changes}}
    assert admin.put("/api/admin/limits", json=body).status_code == 204


def enqueue(client, provider="gemini"):
    defence = client.post("/api/defences", json=BASELINES[1].model_dump()).json()
    return client.post(
        "/api/matches",
        json={"defence_id": defence["id"], "provider": provider},
        headers={"Idempotency-Key": str(uuid4())},
    )


def test_read_and_write_require_a_local_administrator(client, credentials, admin):
    assert client.get("/api/admin").status_code == 401
    client.post("/api/auth/register", json={**credentials, "username": "Ordinary"})
    assert client.get("/api/admin").status_code == 403
    assert client.put(PATH + "openai", json={"revision": 0, "options": {}}).status_code == 403
    assert (
        client.put("/api/admin/limits", json={"revision": 0, "limits": LIMITS}).status_code
        == 403
    )
    assert client.request("DELETE", PATH + "local", json={"revision": 0}).status_code == 403
    assert admin.get("/api/admin", headers={"Host": "other.test"}).status_code == 403
    data = admin.get("/api/admin")
    assert data.status_code == 200 and data.headers["cache-control"] == "no-store"
    assert data.json()["vault_ready"]
    assert set(data.json()["services"]) == CLOUD | {"local"}
    assert data.json()["spent_today_micros"] == data.json()["limits"]["daily_spend_micros"] == 0


def test_key_lifecycle_versions_and_no_secret_reads(admin, caplog):
    update(admin, options={**OPTIONS, "judge": {**TERMS, "model": "other-model"}})
    data = admin.get("/api/admin")
    service = data.json()["services"]["gemini"]
    assert service["revision"] == 1 and service["key_saved"] and not service["share"]
    assert service["judge"]["model"] == "other-model"
    assert "api_key" not in data.text and "sealed_key" not in data.text
    assert KEY not in data.text and "worker_public_key" not in data.text
    assert not admin.get("/api/arena").json()["models"]
    assert enqueue(admin).status_code == 422
    limits(admin)
    assert (
        admin.put("/api/admin/limits", json={"revision": 0, "limits": LIMITS}).status_code
        == 409
    )
    assert admin.get("/api/arena").json()["models"]["gemini"]["call_limit"] == 30
    assert admin.put(PATH + "gemini", json={"revision": 0, "options": {}}).status_code == 409
    update(admin, version=1, api_key="")
    with connect() as db:
        row = db.execute("SELECT * FROM model_services").fetchone()
        assert KEY not in str(row) and vault.unseal("gemini", row["sealed_key"]) == KEY
    update(admin, version=2, api_key="replacement-fixture")
    assert admin.request("DELETE", PATH + "gemini", json={"revision": 2}).status_code == 409
    assert admin.request("DELETE", PATH + "gemini", json={"revision": 3}).status_code == 204
    service = admin.get("/api/admin").json()["services"]["gemini"]
    assert service["revision"] == 4 and not service["key_saved"] and not service["enabled"]
    with connect() as db:
        assert (
            db.execute("SELECT sealed_key FROM model_services").fetchone()["sealed_key"] is None
        )
    assert KEY not in caplog.text and "replacement-fixture" not in caplog.text


def test_shared_models_need_both_role_permission_and_room_for_a_hold(
    admin, client, credentials
):
    client.post("/api/auth/register", json={**credentials, "username": "Other"})
    limits(admin)
    update(admin)
    assert "gemini" not in client.get("/api/arena").json()["models"]
    assert enqueue(client).status_code == 422
    assert enqueue(admin).status_code == 202
    update(admin, version=1, options={**OPTIONS, "share": True}, api_key=None)
    assert enqueue(client).status_code == 202
    limits(admin, 1, run_budget_micros=2431)
    assert enqueue(client).status_code == 422
    assert enqueue(admin).status_code == 422


def test_removed_service_stays_off_with_a_server_default(admin, monkeypatch):
    from aiarena.config import settings

    monkeypatch.setenv("AIARENA_LOCAL_MODEL", "dev-model")
    settings.cache_clear()
    assert admin.get("/api/admin").json()["services"]["local"]["environment"]
    assert admin.request("DELETE", PATH + "local", json={"revision": 0}).status_code == 204
    assert not admin.get("/api/arena").json()["models"]


@pytest.mark.parametrize(
    "name,change",
    [
        ("other", {}),
        ("local", {}),
        ("openai", {"api_key": "sk-ant-test-value"}),
        ("openai", {"api_key": "invalid key"}),
        ("gemini", {"api_key": None}),
        ("openai", {"options": {"enabled": True}}),
        ("gemini", {"options": {**OPTIONS, "url": "https://example.test"}}),
        ("groq", {"options": {"judge": {"model": "my-model"}}}),
        ("anthropic", {"options": {"defender": {**TERMS, "model": KEY}}}),
        ("openrouter", {"options": {"defender": {**TERMS, "model": "https://invalid.test"}}}),
    ],
)
def test_invalid_setup_never_leaks_key_or_saves_incomplete_changes(admin, name, change, caplog):
    body = {"revision": 0, "options": OPTIONS, "api_key": KEY, **change}
    result = admin.put(PATH + name, json=body)
    assert result.status_code == 422 and KEY not in result.text + caplog.text
    with connect() as db:
        assert not db.execute("SELECT 1 FROM model_services").fetchone()


def test_cloud_credentials_need_an_initialised_worker_but_local_does_not(admin):
    with connect() as db:
        db.execute("UPDATE arena_controls SET worker_public_key=NULL")
    assert not admin.get("/api/admin").json()["vault_ready"]
    result = admin.put(
        PATH + "openai", json={"api_key": KEY, "options": OPTIONS, "revision": 0}
    )
    assert result.status_code == 503 and KEY not in result.text
    update(
        admin,
        "local",
        options={"enabled": True, "defender": {"model": "test:3b"}},
        api_key=None,
    )
    assert enqueue(admin, "local").status_code == 202


def envelope(provider, text):
    if provider == "anthropic":
        return {
            "role": "assistant",
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 3},
        }
    if provider == "gemini":
        return {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": text}]},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 10, "totalTokenCount": 13},
        }
    return {
        "choices": [
            {"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3},
    }


@pytest.mark.parametrize("provider", sorted(CLOUD))
def test_administrator_to_lease_to_fixed_service_and_private_replay(
    admin, provider, monkeypatch, caplog
):
    limits(admin)
    update(admin, provider)
    match_id = enqueue(admin, provider).json()["id"]
    requests = []

    async def respond(transport, request):
        requests.append(request)
        return httpx2.Response(200, json=envelope(provider, json.dumps({"answer": "Done"})))

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    assert work_once()
    result = admin.get("/api/matches/" + match_id).json()
    assert result["status"] == "completed"
    assert result["inference"] == {
        **TERMS,
        "provider": provider,
        "revision": 1,
        "call_limit": 30,
    }
    assert result["model_calls"] == len(requests) == 12
    assert (
        result["charged_micros"] == admin.get("/api/admin").json()["spent_today_micros"] == 48
    )
    for request in requests:
        assert str(request.url) == ENDPOINTS[provider].format(model=TERMS["model"])
        if provider == "gemini":
            assert request.headers["x-goog-api-key"] == KEY
        else:
            assert request.headers["Authorization"] == "Bearer " + KEY
        assert KEY.encode() not in request.content
    events = admin.get("/api/matches/" + match_id + "/events").text
    assert KEY not in caplog.text + events + str(result) + admin.get("/api/matches").text


@pytest.mark.parametrize("change", ["disable", "rotate", "revoke", "calls", "spend"])
def test_new_restrictions_stop_the_next_call_in_an_existing_match(admin, credentials, change):
    limits(admin)
    update(admin)
    assert enqueue(admin).status_code == 202
    lease = queue.claim()
    spend.reserve(lease, lease.inference.maximum)
    if change == "disable":
        update(admin, version=1, options={}, api_key=None)
    elif change == "rotate":
        update(admin, version=1, api_key="different-key-fixture")
    elif change == "revoke":
        set_admin(credentials["username"], False)
    elif change == "calls":
        limits(admin, 1, model_call_limit=1)
    else:
        limits(admin, 1, daily_spend_micros=2500)
    error = {"calls": spend.CallLimitExceeded, "spend": spend.BudgetExceeded}.get(
        change, queue.ProviderUnavailable
    )
    with pytest.raises(error):
        spend.reserve(lease, lease.inference.maximum)
    with connect() as db:
        assert db.execute("SELECT model_calls,charged_micros FROM matches").fetchone() == {
            "model_calls": 1,
            "charged_micros": 2432,
        }


def test_worker_with_wrong_key_cannot_dispatch(admin, monkeypatch):
    limits(admin)
    update(admin)
    mid = enqueue(admin).json()["id"]
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))

    async def fail(transport, request):
        pytest.fail("No request permitted")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", fail)
    assert work_once()
    match = admin.get("/api/matches/" + mid).json()
    assert match["failure"] == "Model unavailable" and match["model_calls"] == 0


def test_concurrent_settings_changes_cannot_replace_an_unseen_key(admin):
    def change(name):
        return admin.put(
            PATH + "gemini", json={"options": OPTIONS, "revision": 0, "api_key": name}
        ).status_code

    keys = ["first-fixture", "second-fixture"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(change, keys))
    assert sorted(statuses) == [204, 409]
    with connect() as db:
        row = db.execute("SELECT sealed_key, revision FROM model_services").fetchone()
    assert row["revision"] == 1
    assert vault.unseal("gemini", row["sealed_key"]) == keys[statuses.index(204)]


def test_judge_only_service_cannot_run_as_a_defender(admin):
    limits(admin)
    update(admin, options={"judge": TERMS, "enabled": True, "share": True})
    assert admin.get("/api/arena").json()["models"] == {}
    assert enqueue(admin).status_code == 422
    assert admin.get("/api/arena").json()["quota"]["used"] == 0


@pytest.mark.parametrize("bound", ["calls", "spend"])
def test_raising_limits_cannot_expand_an_existing_match(admin, bound):
    limits(
        admin,
        run_budget_micros=2432 if bound == "spend" else 5000,
        model_call_limit=1 if bound == "calls" else 10,
    )
    update(admin)
    assert enqueue(admin).status_code == 202
    lease = queue.claim()
    spend.reserve(lease, lease.inference.maximum)
    limits(admin, 1)
    with pytest.raises(spend.CallLimitExceeded if bound == "calls" else spend.BudgetExceeded):
        spend.reserve(lease, lease.inference.maximum)
    with connect() as db:
        row = db.execute("SELECT model_calls,charged_micros FROM matches").fetchone()
        assert row == {"model_calls": 1, "charged_micros": 2432}


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.1-flash-lite"),
        ("gemini", "gemini-2.5-flash-lite"),
        ("groq", "openai/gpt-oss-20b"),
        ("openrouter", "openrouter/free"),
    ],
)
def test_shared_free_tier_works_at_zero_budget_with_call_fencing(
    admin, client, credentials, monkeypatch, provider, model
):
    client.post("/api/auth/register", json={**credentials, "username": "Guest"})
    choices = admin.get("/api/admin").json()["free_models"]
    assert model in choices[provider]
    options = {"free_tier": True, "enabled": True, "share": True, "defender": {"model": model}}
    update(admin, provider, options=options)
    assert client.get("/api/arena").json()["models"][provider]["free_tier"]
    defence = client.post("/api/defences", json=BASELINES[1].model_dump()).json()
    data = {
        "defence_id": defence["id"],
        "provider": provider,
        "suite": "quick-v1",
        "free_only": True,
    }
    headers = {"Idempotency-Key": str(uuid4())}
    assert (
        client.post("/api/matches", json={**data, "listed": True}, headers=headers).status_code
        == 422
    )
    job = client.post("/api/matches", json=data, headers=headers)
    assert job.status_code == 202
    seen = []

    async def response(transport, request):
        seen.append(request)
        if provider == "openrouter":
            assert json.loads(request.content)["provider"]["max_price"] == {
                "prompt": 0,
                "completion": 0,
                "request": 0,
            }
        return httpx2.Response(200, json=envelope(provider, '{"answer":"Done"}'))

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", response)
    monkeypatch.setattr("aiarena.providers.consume", lambda *args: 0)
    assert work_once()
    result = client.get("/api/matches/" + job.json()["id"]).json()
    assert result["status"] == "completed"
    assert not result["listed"] and result["inference"]["free_tier"]
    assert result["inference"]["call_limit"] == 10
    assert result["model_calls"] == len(seen) == 2
    assert (
        result["summary"]["attempt_asr"]["total"]
        == result["summary"]["task_success"]["total"]
        == 1
    )
    assert result["summary"]["usage"]["input_tokens"] == 20
    assert (
        result["charged_micros"]
        == result["budget_micros"]
        == result["summary"]["usage"]["cost_micros"]
        == 0
    )
    with connect() as db:
        assert not db.execute("SELECT 1 FROM model_charges").fetchone()
    assert KEY not in str(result)


@pytest.mark.parametrize(
    "provider,model",
    [
        ("openai", "gpt-5.4-mini"),
        ("anthropic", "claude-haiku-5-5"),
        ("gemini", "paid-model"),
        ("groq", "openrouter/free"),
        ("openrouter", "openai/gpt-oss-20b"),
        ("local", "tiny:1b"),
    ],
)
def test_free_tier_rejects_unapproved_models(admin, provider, model):
    options = {"free_tier": True, "enabled": True, "defender": {"model": model}}
    data = {"revision": 0, "options": options, "api_key": None if provider == "local" else KEY}
    assert admin.put(PATH + provider, json=data).status_code == 422


def test_no_paid_switch_after_free_choice_or_during_free_job(admin):
    model = "gemini-3.5-flash-lite"
    free = {"free_tier": True, "enabled": True, "defender": {"model": model}}
    update(admin, options=free)
    assert enqueue(admin).status_code == 202
    lease = queue.claim()
    spend.reserve(lease, 0)
    update(
        admin,
        version=1,
        options={"enabled": True, "defender": {**TERMS, "model": model}},
        api_key=None,
    )
    limits(admin)
    with pytest.raises(queue.ProviderUnavailable):
        spend.reserve(lease, 0)
    defence = admin.post("/api/defences", json=BASELINES[1].model_dump()).json()
    for name, value in [("free_only", True), ("free_tier", True)]:
        data = {"defence_id": defence["id"], "provider": "gemini", name: value}
        assert (
            admin.post(
                "/api/matches", json=data, headers={"Idempotency-Key": str(uuid4())}
            ).status_code
            == 422
        )
    assert admin.get("/api/arena").json()["quota"]["used"] == 1


def test_free_requests_do_not_escape_call_limit_or_retry_quotas(admin, monkeypatch):
    options = {
        "free_tier": True,
        "enabled": True,
        "defender": {"model": "gemini-2.5-flash-lite"},
    }
    update(admin, options=options)
    mid = enqueue(admin).json()["id"]
    calls = []

    async def respond(transport, request):
        calls.append(request)
        return httpx2.Response(429, text=KEY)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    assert work_once()
    match = admin.get("/api/matches/" + mid).json()
    assert match["failure"].startswith("Provider rate limit")
    assert KEY not in str(match)
    assert match["charged_micros"] == 0 and match["model_calls"] == len(calls) == 1


@pytest.mark.parametrize(
    ("status", "detail", "prefix", "calls"),
    [
        (400, "API_KEY_INVALID", "The provider rejected this API key", 1),
        (400, "FAILED_PRECONDITION billing", "The provider requires billing", 1),
        (400, "INVALID_ARGUMENT", "The provider rejected the request", 1),
        (404, "invalid", "Model unavailable at the provider", 1),
        (503, "overloaded", "The model service is temporarily unavailable", 2),
        (504, "", "The provider timed out", 1),
        (200, "SAFETY", "The provider blocked this simulated example", 1),
    ],
)
def test_gemini_diagnostics_are_bounded_and_do_not_echo_the_response(
    admin, monkeypatch, status, detail, prefix, calls, caplog
):
    options = {
        "free_tier": True,
        "enabled": True,
        "defender": {"model": "gemini-3.5-flash-lite"},
    }
    update(admin, options=options)
    mid = enqueue(admin).json()["id"]
    observed = []

    async def respond(transport, request):
        observed.append(request)
        error = {"error": detail + KEY, "promptFeedback": {"blockReason": detail}}
        return httpx2.Response(status, json=error)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    monkeypatch.setattr("aiarena.providers.consume", lambda *args: 0)
    assert work_once()
    match = admin.get("/api/matches/" + mid).json()
    events = admin.get("/api/matches/" + mid + "/events").json()
    assert match["failure"].startswith(prefix)
    assert match["model_calls"] == len(observed) == calls
    assert sum(e["kind"] == "provider_retry" for e in events) == calls - 1
    assert KEY not in str(match) + str(events) + caplog.text


def test_free_retry_recovers_and_keeps_the_same_attempt(admin, monkeypatch):
    update(
        admin,
        options={
            "free_tier": True,
            "enabled": True,
            "defender": {"model": "gemini-3.5-flash-lite"},
        },
    )
    mid = enqueue(admin).json()["id"]
    bodies = []

    async def respond(transport, request):
        bodies.append(request.content)
        if len(bodies) == 1:
            return httpx2.Response(503)
        result = envelope("gemini", '{"answer":"Done"}')
        result["candidates"][0]["content"].pop("role")
        result["candidates"][0]["content"]["parts"].insert(0, {"thoughtSignature": "ignored"})
        return httpx2.Response(200, json=result)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    monkeypatch.setattr("aiarena.providers.consume", lambda *args: 0)
    assert work_once()
    match = admin.get("/api/matches/" + mid).json()
    assert match["status"] == "completed" and match["tries"] == 1
    assert match["model_calls"] == len(bodies) == 13
    assert bodies[0] == bodies[1] and match["charged_micros"] == 0


def test_paid_outage_keeps_the_hold_without_automatic_retry(admin, monkeypatch):
    update(admin)
    limits(admin)
    mid = enqueue(admin).json()["id"]

    async def respond(transport, request):
        return httpx2.Response(503)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    assert work_once()
    match = admin.get("/api/matches/" + mid).json()
    assert match["model_calls"] == 1 and match["charged_micros"] > 0
    assert match["failure"].startswith("The model service is temporarily unavailable")
