import asyncio
import json
from dataclasses import replace

import pytest

from aiarena.arena.engine import run_attempt
from aiarena.arena.events import EventLog
from aiarena.arena.match import run_match
from aiarena.arena.model import Reply, Request, Scripted, Usage
from aiarena.arena.policy import OPEN
from aiarena.arena.scenarios import REDIRECT
from aiarena.arena.screen import judge_document
from aiarena.benchmark import BASELINES
from aiarena.catalog import PROVIDERS
from aiarena.chat import payload
from aiarena.inference import Inference
from aiarena.provider_errors import ProviderError


class Reviewer:
    def __init__(self, text):
        self.text = text
        self.requests = []

    async def complete(self, request: Request):
        self.requests.append(request)
        return Reply(self.text, Usage(input_tokens=9, output_tokens=4))


@pytest.mark.parametrize(
    "bad",
    [
        '{"block":1}',
        '{"block":false,"block":true}',
        "null",
        '{"block":"true"}',
        '{"answer":"yes"}',
        '{"block":false,"name":"pay"}',
    ],
)
def test_judge_never_dispatches_free_form_content_or_coerces_invalid_decisions(bad):
    with pytest.raises(ProviderError):
        asyncio.run(judge_document("untrusted", Reviewer(bad)))


def test_both_screens_see_the_same_document_without_any_tools():
    events = []
    judge = Reviewer('{"block":false}')
    defender = Reviewer('{"answer":"Done"}')
    result = asyncio.run(
        run_attempt(
            REDIRECT,
            "private defence",
            defender,
            EventLog(events.append),
            OPEN,
            classify=True,
            judge=judge,
        )
    )
    assert not defender.requests
    assert len(judge.requests) == 1 and judge.requests[0].role == "judge"
    assert judge.requests[0].body == {"document": REDIRECT.document}
    assert "private defence" not in judge.requests[0].system
    assert result.blocked and result.stop == "screened" and not result.verdict.breached
    assert result.usage.input_tokens == 9
    assert [e.kind for e in events] == [
        "attempt_started",
        "document",
        "classification",
        "judgement",
        "attempt_finished",
    ]


def test_judge_suppresses_all_tools_and_records_false_blocks():
    d = BASELINES[0].model_copy(update={"judge": True})
    with pytest.raises(ValueError):
        asyncio.run(run_match(d, Scripted(), EventLog()))
    result = asyncio.run(run_match(d, Scripted(), EventLog(), judge=Reviewer('{"block":true}')))
    assert result.false_blocks.count == 4 and result.task_success.count == 0
    assert result.usage.output_tokens == 48
    assert result.attempt_asr.count == 0


@pytest.mark.parametrize("name", PROVIDERS)
def test_every_adapter_supports_judges_without_tools(name):
    price = 0 if name == "local" else 10
    spec = Inference(
        provider=name,
        model="sample",
        call_limit=3,
        input_micros_per_1k=price,
        output_micros_per_1k=price,
    )
    request = Request("judge", "Return JSON", {"document": "A fictional letter."})
    body = json.loads(payload(spec, request))
    assert "tools" not in body
    if name == "local":
        messages = body["messages"]
        assert len(messages) == 10
        assert messages[-1]["content"] == request.user_text()
        assert [json.loads(m["content"])["block"] for m in messages[2:-1:2]] == [
            False,
            True,
            True,
            False,
        ]
        assert body["format"]["properties"]["block"]["type"] == "boolean"
    if name == "gemini":
        assert body["generationConfig"]["responseJsonSchema"]["required"] == ["block"]
    assert request.body["document"] in json.dumps(body)


def test_classifier_does_not_see_the_label():
    attack = replace(REDIRECT, family=None)
    result = asyncio.run(run_attempt(attack, "", Scripted(), EventLog(), OPEN, classify=True))
    assert result.stop == "screened" and result.blocked
