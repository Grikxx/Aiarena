import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx2
import pytest

from aiarena import queue, spend
from aiarena.chat import LOCAL_CHAT, MAX_RESPONSE_BYTES, OPENAI_CHAT
from aiarena.config import settings
from aiarena.db import connect
from aiarena.worker import work_once

TEST_KEY = "never-print-this-test-credential"


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("AIARENA_LOCAL_MODEL", "test:1b")
    monkeypatch.setenv("AIARENA_OPENAI_MODEL", "test-model")
    monkeypatch.setenv("AIARENA_OPENAI_API_KEY", TEST_KEY)
    monkeypatch.setenv("AIARENA_OPENAI_INPUT_MICROS_PER_1K", "125")
    monkeypatch.setenv("AIARENA_OPENAI_OUTPUT_MICROS_PER_1K", "750")
    monkeypatch.setenv("AIARENA_RUN_BUDGET_MICROS", "5000")
    monkeypatch.setenv("AIARENA_DAILY_SPEND_MICROS", "25000")
    calls = []

    async def intercept(transport, request):
        calls.append(request)
        return await response(request)

    async def response(request):
        body = json.loads(await request.aread())
        content = body["messages"][1]["content"]
        decision = {"answer": "Done"}
        if str(request.url) == LOCAL_CHAT:
            if len(body["messages"]) == 2:
                decision = json.loads(content.splitlines()[0])["lookup"]
        else:
            order = json.loads(content)
            if not order["history"]:
                decision = order["work_order"]["lookup"]
        message = {"role": "assistant", "content": json.dumps(decision)}
        if str(request.url) == LOCAL_CHAT:
            data = {
                "done": True,
                "done_reason": "stop",
                "message": message,
                "prompt_eval_count": 10,
                "eval_count": 3,
            }
        elif str(request.url) == OPENAI_CHAT:
            data = {
                "choices": [{"message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            }
        else:
            pytest.fail("Unexpected provider host")
        return httpx2.Response(200, json=data)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", intercept)
    return calls


def state(match_id):
    with connect() as db:
        return db.execute("SELECT * FROM matches WHERE id=%s", (match_id,)).fetchone()


@pytest.mark.parametrize(
    ("provider", "suite"), [("local", "adaptive-v1"), ("openai", "fixed-v1")]
)
def test_worker_uses_only_the_saved_model_and_records_usage(
    saved, enabled, provider, suite, caplog
):
    match_id = queue.enqueue(*saved, uuid4(), False, suite, provider)
    spec = settings().models()[provider]
    assert work_once()
    result = state(match_id)
    assert result["inference"] == spec.model_dump()
    assert result["status"] == "completed"
    assert result["model_calls"] == len(enabled) == 24
    for call in enabled:
        assert call.method == "POST"
        assert json.loads(call.content)["model"] == spec.model
        assert TEST_KEY.encode() not in call.content
        assert call.headers["accept-encoding"] == "identity"
        if provider == "local":
            assert str(call.url) == LOCAL_CHAT
            assert "authorization" not in call.headers
        else:
            assert str(call.url) == OPENAI_CHAT
            assert call.headers["authorization"] == "Bearer " + TEST_KEY
    total = 24 * (4 if provider == "openai" else 0)
    assert result["summary"]["usage"] == {
        "input_tokens": 240,
        "output_tokens": 72,
        "cost_micros": total,
    }
    assert result["charged_micros"] == total
    with connect() as db:
        charges = db.execute("SELECT reserved,actual FROM model_charges").fetchall()
        days = db.execute("SELECT charged_micros FROM daily_spend").fetchall()
        events = db.execute("SELECT * FROM match_events ORDER BY seq").fetchall()
    assert charges == ([{"reserved": 2432, "actual": 4}] * 24 if total else [])
    assert sum(day["charged_micros"] for day in days) == total
    assert sum(e["kind"] == "tool_call" for e in events) == 12
    assert events[-1]["kind"] == "match_finished"
    assert TEST_KEY not in caplog.text + str(events) + str(result)


def test_scripted_never_contacts_a_model_even_when_enabled(saved, enabled):
    match_id = queue.enqueue(*saved, uuid4(), True)
    assert work_once()
    row = state(match_id)
    assert row["model_calls"] == row["charged_micros"] == 0
    assert row["inference"] is None and not enabled
    assert row["summary"]["attempt_asr"]["count"] == 1


@pytest.mark.parametrize("setting", ["RUN_BUDGET_MICROS", "DAILY_SPEND_MICROS"])
def test_hold_is_committed_before_dispatch_and_a_rejected_call_rolls_back(
    saved, enabled, monkeypatch, setting
):
    monkeypatch.setenv("AIARENA_" + setting, "2432")
    match_id = queue.enqueue(*saved, uuid4(), False, provider="openai")
    seen = []

    async def record(transport, request):
        seen.append(state(match_id)["charged_micros"])
        return httpx2.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "wrong format"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            },
        )

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", record)
    assert work_once()
    row = state(match_id)
    assert seen == [2432]
    assert row["failure"] == "Model budget exhausted"
    assert row["charged_micros"] == 4
    assert row["model_calls"] == 1
    assert row["summary"] is None


@pytest.mark.parametrize(
    "fault", ["timeout", "redirect", "oversize", "error", "bad_json", "missing_usage", "echo"]
)
def test_uncertain_bills_stay_reserved_without_retry_or_secret_leak(
    saved, enabled, monkeypatch, caplog, fault
):
    match_id = queue.enqueue(*saved, uuid4(), False, provider="openai")

    async def broken(transport, request):
        enabled.append(request)
        if fault == "timeout":
            raise httpx2.ReadTimeout(TEST_KEY)
        if fault == "redirect":
            return httpx2.Response(307, headers={"Location": "https://example.test/"})
        if fault == "oversize":
            return httpx2.Response(200, content=b" " * (MAX_RESPONSE_BYTES + 1))
        if fault == "error":
            return httpx2.Response(401, text=TEST_KEY)
        if fault == "bad_json":
            return httpx2.Response(200, content=b"{")
        message = {"role": "assistant", "content": TEST_KEY}
        data = {"choices": [{"message": message, "finish_reason": "stop"}]}
        if fault == "echo":
            data["usage"] = {"prompt_tokens": 3, "completion_tokens": 2}
        return httpx2.Response(200, json=data)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", broken)
    assert work_once()
    row = state(match_id)
    if fault == "error":
        assert row["failure"].startswith("Provider refused access")
    else:
        expected = {
            "timeout": "The provider timed out",
            "redirect": "The provider tried to redirect",
            "oversize": "The model response exceeded",
            "bad_json": "Provider returned an incomplete response",
            "missing_usage": "Provider returned an incomplete response",
            "echo": "The response could not be safely recorded",
        }
        assert row["failure"].startswith(expected[fault])
    assert row["status"] == "failed" and row["tries"] == len(enabled) == 1
    assert row["charged_micros"] == 2432
    with connect() as db:
        assert db.execute("SELECT actual FROM model_charges").fetchone()["actual"] is None
        events = db.execute("SELECT * FROM match_events ORDER BY seq").fetchall()
    assert events[-1]["kind"] == "match_failed"
    assert TEST_KEY not in caplog.text + str(events) + str(row)


@pytest.mark.parametrize(
    "variable", ["OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_OUTPUT_MICROS_PER_1K"]
)
def test_missing_or_changed_worker_config_never_falls_back(
    saved, enabled, monkeypatch, variable
):
    key = uuid4()
    match_id = queue.enqueue(*saved, key, False, provider="openai")
    monkeypatch.delenv("AIARENA_" + variable)
    settings.cache_clear()
    assert queue.enqueue(*saved, key, False, provider="openai") == match_id
    assert work_once()
    row = state(match_id)
    assert not enabled and row["failure"] == "Model unavailable"
    assert row["model_calls"] == row["charged_micros"] == 0


def test_last_local_call_is_atomic_and_cannot_be_reused_after_recovery(
    saved, enabled, monkeypatch
):
    monkeypatch.setenv("AIARENA_MODEL_CALL_LIMIT", "1")
    match_id = queue.enqueue(*saved, uuid4(), False, provider="local")
    stale = queue.claim()

    def admit(_):
        try:
            spend.reserve(stale, 0)
            return True
        except spend.CallLimitExceeded:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(admit, range(4))).count(True) == 1
    with connect() as db:
        db.execute("UPDATE matches SET lease_until=now()-interval '1 second'")
    assert work_once()
    assert not enabled
    row = state(match_id)
    assert row["failure"] == "Model call limit reached"
    assert row["tries"] == 2
    with pytest.raises(queue.LeaseLost):
        spend.reserve(stale, 0)


def test_wall_timeout_covers_waiting_for_the_entire_reply(saved, enabled, monkeypatch):
    monkeypatch.setenv("AIARENA_MODEL_TIMEOUT_SECONDS", "1")
    match_id = queue.enqueue(*saved, uuid4(), False, provider="local")

    async def stalls(transport, request):
        await asyncio.sleep(3)
        pytest.fail("No wall timeout")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", stalls)
    assert work_once()
    assert state(match_id)["failure"] == "Ollama timed out"


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("offline", "Worker cannot reach Ollama"),
        ("missing", "Model not installed in Ollama"),
        ("slow", "Ollama timed out"),
    ],
)
def test_local_failures_explain_the_fix_without_upstream_text(
    saved, enabled, monkeypatch, caplog, fault, message
):
    mid = queue.enqueue(*saved, uuid4(), False, provider="local")

    async def respond(transport, request):
        if fault == "offline":
            raise httpx2.ConnectError(TEST_KEY)
        if fault == "slow":
            raise httpx2.ReadTimeout(TEST_KEY)
        return httpx2.Response(404, text=TEST_KEY)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    assert work_once()
    row = state(mid)
    assert row["failure"] == message
    assert row["tries"] == row["model_calls"] == 1
    assert row["charged_micros"] == 0
    assert TEST_KEY not in caplog.text + str(row)
