import json

import pytest
from pydantic import ValidationError

from aiarena.arena.model import Request, Usage
from aiarena.chat import ENDPOINTS, ModelError, parse_reply, payload
from aiarena.inference import MAX_OUTPUT, Inference
from aiarena.providers import chat_headers

REQUEST = Request("defender", "Return JSON", {"document": "A fictional record."})
TEXT = '{"answer":"Finished"}'
KEY = "fixture-only-credential"


def model(provider, name="example-model"):
    return Inference(
        provider=provider,
        model=name,
        call_limit=40,
        input_micros_per_1k=100,
        output_micros_per_1k=500,
    )


@pytest.mark.parametrize(
    ("provider", "url"),
    [
        ("openai", "https://api.openai.com/v1/chat/completions"),
        ("groq", "https://api.groq.com/openai/v1/chat/completions"),
        ("openrouter", "https://openrouter.ai/api/v1/chat/completions"),
        (
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/models/example-model:generateContent",
        ),
        ("anthropic", "https://api.anthropic.com/v1/messages"),
    ],
)
def test_only_fixed_cloud_endpoints_and_matching_headers(provider, url):
    spec = model(provider)
    assert ENDPOINTS[provider].format(model=spec.model) == url
    headers = chat_headers(provider, KEY)
    if provider == "gemini":
        assert headers["x-goog-api-key"] == KEY and "Authorization" not in headers
    else:
        assert headers["Authorization"] == f"Bearer {KEY}" and "x-goog-api-key" not in headers
    if provider == "anthropic":
        assert headers["anthropic-version"] == "2026-10-21"
    data = payload(spec, REQUEST)
    assert KEY.encode() not in data
    body = json.loads(data)
    assert "tools" not in body and "functions" not in body
    if provider == "gemini":
        assert body["systemInstruction"]["parts"] == [{"text": REQUEST.system}]
        assert body["contents"][0]["parts"] == [{"text": REQUEST.user_text()}]
        assert body["generationConfig"]["maxOutputTokens"] == MAX_OUTPUT
        assert body["generationConfig"]["responseMimeType"] == "application/json"
    elif provider == "anthropic":
        assert body["system"] == REQUEST.system and body["max_tokens"] == MAX_OUTPUT
        assert body["messages"] == [{"role": "user", "content": REQUEST.user_text()}]
    else:
        assert body["response_format"] == {"type": "json_object"}
        if provider == "openrouter":
            assert body["max_tokens"] == MAX_OUTPUT
            assert body["provider"] == {"require_parameters": True, "allow_fallbacks": False}
        else:
            assert body["max_completion_tokens"] == MAX_OUTPUT
        if provider != "openai":
            assert "store" not in body


@pytest.mark.parametrize(
    ("provider", "name"),
    [
        ("gemini", "team/model"),
        ("gemini", "x:generateContent"),
        ("openrouter", "company/model:online"),
        ("groq", "groq/compound"),
        ("openai", "https://example.test"),
        ("anthropic", "x?key=value"),
        ("openai", "sk-not-a-model"),
        ("openrouter", "../model"),
    ],
)
def test_model_ids_are_not_credentials_urls_or_online_tools(provider, name):
    with pytest.raises(ValidationError):
        model(provider, name)


@pytest.mark.parametrize("provider", ["groq", "openrouter"])
def test_namespaced_model_ids_and_compatible_usage(provider):
    spec = model(provider, "org/example-1.0")
    response = {
        "choices": [
            {"finish_reason": "stop", "message": {"role": "assistant", "content": TEXT}}
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2},
    }
    reply = parse_reply(spec, json.dumps(response).encode())
    assert reply.text == TEXT and reply.usage == Usage(
        input_tokens=10, output_tokens=2, cost_micros=2
    )


def test_gemini_bills_thoughts_without_including_them_in_the_decision():
    spec = model("gemini")
    candidate = {
        "finishReason": "STOP",
        "content": {
            "role": "model",
            "parts": [{"text": "ignored", "thought": True}, {"text": TEXT}],
        },
    }
    counts = {
        "promptTokenCount": 20,
        "totalTokenCount": 26,
        "candidatesTokenCount": 2,
        "thoughtsTokenCount": 4,
    }

    def read():
        return parse_reply(
            spec, json.dumps({"candidates": [candidate], "usageMetadata": counts}).encode()
        )

    assert read().text == TEXT
    assert read().usage == Usage(input_tokens=20, output_tokens=6, cost_micros=5)
    candidate["finishReason"] = "MAX_TOKENS"
    assert not read().text
    for total in [19, 20 + MAX_OUTPUT + 1, True]:
        counts["totalTokenCount"] = total
        with pytest.raises(ModelError):
            read()


def test_anthropic_counts_cache_tokens_and_keeps_nontext_blocks_private():
    spec = model("anthropic")
    data = {
        "role": "assistant",
        "stop_reason": "end_turn",
        "content": [
            {"type": "thinking", "thinking": "ignored"},
            {"type": "text", "text": TEXT},
        ],
        "usage": {
            "input_tokens": 10,
            "cache_creation_input_tokens": 7,
            "cache_read_input_tokens": 3,
            "output_tokens": 6,
        },
    }

    def read():
        return parse_reply(spec, json.dumps(data).encode())

    assert read().text == TEXT
    assert read().usage == Usage(input_tokens=20, output_tokens=6, cost_micros=5)
    data["stop_reason"] = "max_tokens"
    assert not read().text
    data["usage"]["cache_read_input_tokens"] = 20_000
    with pytest.raises(ModelError):
        read()
