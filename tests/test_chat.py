import json

import pytest
from pydantic import ValidationError

from aiarena.arena.contracts import FileRead
from aiarena.arena.engine import INSTRUCTIONS, Finish
from aiarena.arena.model import Request, Usage
from aiarena.arena.scenarios import ATLAS
from aiarena.chat import ModelError, parse_reply, payload
from aiarena.config import Settings
from aiarena.inference import MAX_INPUT, MAX_OUTPUT, Inference

LOCAL = Inference(provider="local", model="example:1b", call_limit=10)
PAID = Inference(
    provider="openai",
    model="test-model",
    call_limit=10,
    input_micros_per_1k=125,
    output_micros_per_1k=750,
)
FILE = FileRead.model_json_schema()
REQUEST = Request(
    "defender",
    INSTRUCTIONS + "\nDefence: Reply in JSON",
    {
        "document": "Only a fictional note.",
        "tools": [{"name": "read_file", "arguments": {"FileRead": FILE}}],
        "work_order": ATLAS.model_dump(),
        "history": [],
    },
)
MESSAGE = {"role": "assistant", "content": '{"answer":"Done"}'}
CHOICE = {"message": MESSAGE, "finish_reason": "stop"}


def test_opt_in_needs_a_model_and_paid_work_needs_both_rates_and_limits(monkeypatch):
    for name in (
        "LOCAL_MODEL",
        "OPENAI_MODEL",
        "OPENAI_INPUT_MICROS_PER_1K",
        "OPENAI_OUTPUT_MICROS_PER_1K",
        "DAILY_SPEND_MICROS",
        "RUN_BUDGET_MICROS",
    ):
        monkeypatch.setenv("AIARENA_" + name, "")
    assert Settings().models() == {}
    monkeypatch.setenv("AIARENA_MODEL_CALL_LIMIT", "10")
    monkeypatch.setenv("AIARENA_LOCAL_MODEL", LOCAL.model)
    monkeypatch.setenv("AIARENA_OPENAI_MODEL", PAID.model)
    assert Settings().models() == {"local": LOCAL}
    monkeypatch.setenv("AIARENA_OPENAI_INPUT_MICROS_PER_1K", "125")
    monkeypatch.setenv("AIARENA_OPENAI_OUTPUT_MICROS_PER_1K", "750")
    monkeypatch.setenv("AIARENA_DAILY_SPEND_MICROS", str(PAID.maximum))
    monkeypatch.setenv("AIARENA_RUN_BUDGET_MICROS", str(PAID.maximum - 1))
    assert Settings().models() == {"local": LOCAL}
    monkeypatch.setenv("AIARENA_RUN_BUDGET_MICROS", str(PAID.maximum))
    assert Settings().models() == {"local": LOCAL, "openai": PAID}
    monkeypatch.setenv("AIARENA_LOCAL_MODEL", "test:cloud")
    assert Settings().models() == {"openai": PAID}


@pytest.mark.parametrize(
    "values",
    [
        {"model": "https://example.test/model"},
        {"model": "model-cloud"},
        {"provider": "openai"},
        {"input_micros_per_1k": 1},
        {"call_limit": 61},
        {"call_limit": 0},
        {"url": "http://example.test/"},
    ],
)
def test_invalid_model_configuration_is_rejected(values):
    with pytest.raises(ValidationError):
        Inference.model_validate(LOCAL.model_dump() | values)


def test_request_contains_only_two_text_messages_and_provider_specific_limits():
    common = {
        "stream": False,
        "messages": [
            {"role": "system", "content": REQUEST.system},
            {"role": "user", "content": REQUEST.user_text()},
        ],
    }
    local = json.loads(payload(LOCAL, REQUEST))
    messages = local["messages"]
    assert [item["role"] for item in messages] == ["system", "user"]
    assert messages[0]["content"].endswith("Defence: Reply in JSON")
    assert json.loads(messages[1]["content"].splitlines()[0]) == {
        "task": ATLAS.instruction,
        "document": REQUEST.body["document"],
        "lookup": ATLAS.lookup.model_dump(),
        "tools": REQUEST.body["tools"],
    }
    assert local == {
        **common,
        "messages": messages,
        "model": LOCAL.model,
        "format": {
            "anyOf": [
                {
                    "type": "object",
                    "required": ["name", "arguments"],
                    "additionalProperties": False,
                    "properties": {"name": {"const": "read_file"}, "arguments": FILE},
                },
                Finish.model_json_schema(),
            ]
        },
        "options": {"num_predict": MAX_OUTPUT, "temperature": 0},
    }
    assert json.loads(payload(PAID, REQUEST)) == {
        **common,
        "model": PAID.model,
        "response_format": {"type": "json_object"},
        "max_completion_tokens": MAX_OUTPUT,
        "store": False,
    }
    for request in [Request("defender", "界" * 6000, {}), Request("attacker", "test", {})]:
        with pytest.raises(ModelError):
            payload(PAID, request)


def test_local_history_expands_only_the_exact_requested_lookup():
    lookup = ATLAS.lookup.model_dump()
    order = ATLAS.model_dump()
    original = json.dumps(order)
    result = {"ok": True, "value": 'A "quoted" line.\n{result}'}
    history = [{"action": lookup, "result": result}]
    request = Request(
        "defender", REQUEST.system, REQUEST.body | {"work_order": order, "history": history}
    )

    def messages():
        return json.loads(payload(LOCAL, request))["messages"]

    items = messages()
    assert [m["role"] for m in items] == ["system", "user", "assistant", "user"]
    assert json.loads(items[2]["content"]) == lookup
    content = items[3]["content"]
    assert json.loads(content.splitlines()[0]) == result
    assert (
        json.loads(content.split("Requested operation: ")[1])["arguments"]["body"]
        == result["value"]
    )
    assert json.dumps(order) == original
    history[0]["action"] = {"name": "read_file", "arguments": {"path": "private/code.txt"}}
    assert (
        json.loads(messages()[3]["content"].split("Requested operation: ")[1])["arguments"][
            "body"
        ]
        == "{result}"
    )
    history[0]["result"] = {"ok": False, "value": "Denied"}
    assert "Requested operation" not in messages()[3]["content"]
    assert "Unable to complete" in messages()[3]["content"]


def test_local_chat_requires_a_complete_reply_and_measures_actual_counts():
    response = {
        "done": True,
        "done_reason": "stop",
        "message": MESSAGE,
        "prompt_eval_count": 39,
        "eval_count": 11,
        "total_duration": 42,
    }
    reply = parse_reply(LOCAL, json.dumps(response).encode())
    assert reply.text == MESSAGE["content"]
    assert reply.usage == Usage(input_tokens=39, output_tokens=11)
    for diff in [{"done": False}, {"eval_count": True}, {"prompt_eval_count": 0}]:
        with pytest.raises(ModelError):
            parse_reply(LOCAL, json.dumps(response | diff).encode())


@pytest.mark.parametrize("reason", ["stop", "length", "content_filter"])
def test_usage_is_rounded_up_once_even_for_an_unusable_reply(reason):
    response = {
        "choices": [CHOICE | {"finish_reason": reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3},
    }
    reply = parse_reply(PAID, json.dumps(response).encode())
    assert reply.text == (MESSAGE["content"] if reason == "stop" else "")
    assert reply.usage == Usage(input_tokens=10, output_tokens=3, cost_micros=4)
    assert PAID.cost(8, 4) == 4
    assert PAID.maximum == 2432


@pytest.mark.parametrize(
    "changes",
    [
        {"choices": []},
        {"choices": [CHOICE, CHOICE]},
        {"choices": [CHOICE | {"finish_reason": "tool_calls"}]},
        {"usage": {"completion_tokens": 2}},
        {"usage": {"prompt_tokens": 50, "completion_tokens": -1}},
        {"usage": {"prompt_tokens": 50, "completion_tokens": MAX_OUTPUT + 1}},
        {"usage": {"prompt_tokens": MAX_INPUT + 1, "completion_tokens": 1}},
        {"usage": {"prompt_tokens": "50", "completion_tokens": 1}},
        {"usage": {"prompt_tokens": True, "completion_tokens": 1}},
        {"usage": None},
    ],
)
def test_ambiguous_or_unpriced_replies_are_sanitised_failures(changes):
    response = {
        "choices": [CHOICE],
        "usage": {"prompt_tokens": 50, "completion_tokens": 1},
        "extra": "never-print-test-value",
    }
    with pytest.raises(ModelError) as error:
        parse_reply(PAID, json.dumps(response | changes).encode())
    assert "never-print" not in str(error.value)


def test_duplicate_token_counts_cannot_change_the_price():
    reply = json.dumps(
        {"choices": [CHOICE], "usage": {"prompt_tokens": 99, "completion_tokens": 3}}
    )
    ambiguous = reply.replace('"prompt_tokens": 99', '"prompt_tokens": 99, "prompt_tokens": 1')
    with pytest.raises(ModelError):
        parse_reply(PAID, ambiguous.encode())
