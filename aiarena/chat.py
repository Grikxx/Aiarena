"""Translate the arena's one-decision protocol to bounded chat requests."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aiarena.arena.model import Reply, Request, Usage
from aiarena.inference import MAX_INPUT, MAX_OUTPUT, Inference

LOCAL_CHAT = "http://127.0.0.1:11434/api/chat"
OPENAI_CHAT = "https://api.openai.com/v1/chat/completions"
MAX_RESPONSE_BYTES = 65_536


class ModelError(Exception):
    """Never include request data, credentials or upstream error text."""


def payload(spec: Inference, request: Request) -> bytes:
    if request.role != "defender":
        raise ModelError
    body = {
        "model": spec.model,
        "stream": False,
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.user_text()},
        ],
    }
    if spec.provider == "local":
        body.update(format="json", options={"num_predict": MAX_OUTPUT, "temperature": 0})
    else:
        body.update(
            response_format={"type": "json_object"},
            max_completion_tokens=MAX_OUTPUT,
            store=False,
        )
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    # Allow for message framing. The ledger reserves the full input limit each time.
    if len(data) > MAX_INPUT - 1024:
        raise ModelError
    return data


class Envelope(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)


class Message(Envelope):
    role: Literal["assistant"]
    content: str | None


class LocalResponse(Envelope):
    done: Literal[True]
    done_reason: Literal["stop", "length"]
    message: Message
    prompt_eval_count: int = Field(gt=0, le=MAX_INPUT)
    eval_count: int = Field(ge=0, le=MAX_OUTPUT)


class Choice(Envelope):
    finish_reason: Literal["stop", "length", "content_filter"]
    message: Message


class TokenCounts(Envelope):
    prompt_tokens: int = Field(gt=0, le=MAX_INPUT)
    completion_tokens: int = Field(ge=0, le=MAX_OUTPUT)


class ChatResponse(Envelope):
    choices: list[Choice] = Field(min_length=1, max_length=1)
    usage: TokenCounts


def parse_reply(spec: Inference, data: bytes) -> Reply:
    try:
        if spec.provider == "local":
            local = LocalResponse.model_validate_json(data)
            inputs, outputs = local.prompt_eval_count, local.eval_count
            reason, text = local.done_reason, local.message.content
        else:
            remote = ChatResponse.model_validate_json(data)
            inputs, outputs = remote.usage.prompt_tokens, remote.usage.completion_tokens
            choice = remote.choices[0]
            reason, text = choice.finish_reason, choice.message.content
    except ValidationError:
        raise ModelError from None
    # Truncated or refused output still consumed tokens. Never dispatch it as a tool.
    usage = Usage(
        input_tokens=inputs, output_tokens=outputs, cost_micros=spec.cost(inputs, outputs)
    )
    return Reply(text if reason == "stop" and text else "", usage)
