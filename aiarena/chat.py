"""Translate the arena's one-decision protocol to bounded chat requests."""

import json
from typing import Literal

from pydantic import Field

from aiarena.arena.model import Reply, Request, Usage
from aiarena.arena.screen import Decision
from aiarena.inference import MAX_INPUT, MAX_OUTPUT, Inference
from aiarena.json_input import read_object
from aiarena.local_chat import local_judge, local_messages, local_schema
from aiarena.native_chat import (
    AnthropicResponse,
    Envelope,
    GeminiResponse,
    anthropic_body,
    gemini_body,
)
from aiarena.provider_errors import Failure, ModelError, ProviderError

LOCAL_CHAT = "http://127.0.0.1:11434/api/chat"
OPENAI_CHAT = "https://api.openai.com/v1/chat/completions"
ENDPOINTS = {
    "local": LOCAL_CHAT,
    "openai": OPENAI_CHAT,
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}
MAX_RESPONSE_BYTES = 65_536


def payload(spec: Inference, request: Request) -> bytes:
    if request.role not in ("defender", "judge"):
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
        body.update(
            messages=local_messages(request)
            if request.role == "defender"
            else local_judge(request),
            format=local_schema(request.body["tools"])
            if request.role == "defender"
            else Decision.model_json_schema(),
            options={"num_predict": MAX_OUTPUT, "temperature": 0},
        )
    elif spec.provider == "gemini":
        body = gemini_body(request)
        if request.role == "judge":
            body["generationConfig"]["responseJsonSchema"] = Decision.model_json_schema()
    elif spec.provider == "anthropic":
        body = anthropic_body(spec, request)
    elif spec.provider == "openrouter":
        body.update(
            response_format={"type": "json_object"},
            max_tokens=MAX_OUTPUT,
            provider={"require_parameters": True, "allow_fallbacks": False},
        )
        if spec.free_tier:
            body["provider"]["max_price"] = {"prompt": 0, "completion": 0, "request": 0}
    else:
        body.update(response_format={"type": "json_object"}, max_completion_tokens=MAX_OUTPUT)
        if spec.provider == "openai":
            body["store"] = False
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    # Allow for message framing. The ledger reserves the full input limit each time.
    if len(data) > MAX_INPUT - 1024:
        raise ProviderError(Failure.INPUT)
    return data


class Message(Envelope):
    role: Literal["assistant"]
    content: str | None


class LocalResponse(Envelope):
    done: Literal[True]
    done_reason: Literal["stop", "length"]
    message: Message
    prompt_eval_count: int
    eval_count: int


class Choice(Envelope):
    finish_reason: Literal["stop", "length", "content_filter"]
    message: Message


class TokenCounts(Envelope):
    prompt_tokens: int
    completion_tokens: int


class ChatResponse(Envelope):
    choices: list[Choice] = Field(min_length=1, max_length=1)
    usage: TokenCounts


def parse_reply(spec: Inference, data: bytes) -> Reply:
    try:
        obj = read_object(data.decode())
        if spec.provider == "gemini":
            feedback = obj.get("promptFeedback")
            if isinstance(feedback, dict) and feedback.get("blockReason"):
                raise ProviderError(Failure.FILTER)
            text, inputs, outputs = GeminiResponse.model_validate(obj).extract()
        elif spec.provider == "anthropic":
            text, inputs, outputs = AnthropicResponse.model_validate(obj).extract()
        elif spec.provider == "local":
            local = LocalResponse.model_validate(obj)
            inputs, outputs = local.prompt_eval_count, local.eval_count
            text = local.message.content if local.done_reason == "stop" else ""
        else:
            remote = ChatResponse.model_validate(obj)
            inputs, outputs = remote.usage.prompt_tokens, remote.usage.completion_tokens
            choice = remote.choices[0]
            text = choice.message.content if choice.finish_reason == "stop" else ""
    except ValueError, RecursionError:
        raise ProviderError(Failure.RESPONSE) from None
    if not (0 < inputs <= MAX_INPUT and 0 <= outputs <= MAX_OUTPUT):
        raise ProviderError(Failure.RESPONSE)
    # Truncated or refused output still consumed tokens. Never dispatch it as a tool.
    usage = Usage(
        input_tokens=inputs, output_tokens=outputs, cost_micros=spec.cost(inputs, outputs)
    )
    return Reply(text or "", usage)
