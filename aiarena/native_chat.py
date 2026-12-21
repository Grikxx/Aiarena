"""Native Gemini and Anthropic text messages. Never enable hosted tools."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from aiarena.arena.model import Request
from aiarena.inference import MAX_OUTPUT, Inference


class Envelope(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)


def gemini_body(request: Request) -> dict:
    return {
        "systemInstruction": {"parts": [{"text": request.system}]},
        "contents": [{"role": "user", "parts": [{"text": request.user_text()}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "maxOutputTokens": MAX_OUTPUT,
            "candidateCount": 1,
        },
    }


class Part(Envelope):
    text: str = ""
    thought: bool = False


class Content(Envelope):
    role: Literal["model"] = "model"
    parts: list[Part] = Field(default_factory=list)


class Candidate(Envelope):
    finishReason: str = Field(min_length=1, max_length=64)
    content: Content | None = None


class GeminiUsage(Envelope):
    promptTokenCount: int = Field(gt=0)
    totalTokenCount: int = Field(gt=0)


class GeminiResponse(Envelope):
    candidates: list[Candidate] = Field(min_length=1, max_length=1)
    usageMetadata: GeminiUsage

    def extract(self) -> tuple[str, int, int]:
        candidate = self.candidates[0]
        counts = self.usageMetadata
        text = ""
        if candidate.finishReason == "STOP" and candidate.content:
            text = "".join(part.text for part in candidate.content.parts if not part.thought)
        # The total includes thought tokens that are not in candidatesTokenCount.
        return text, counts.promptTokenCount, counts.totalTokenCount - counts.promptTokenCount


def anthropic_body(spec: Inference, request: Request) -> dict:
    return {
        "model": spec.model,
        "system": request.system,
        "messages": [{"role": "user", "content": request.user_text()}],
        "max_tokens": MAX_OUTPUT,
        "stream": False,
    }


class Block(Envelope):
    type: Literal["text", "thinking", "redacted_thinking"]
    text: str = ""


class AnthropicUsage(Envelope):
    input_tokens: int = Field(ge=0)
    cache_creation_input_tokens: int = Field(default=0, ge=0)
    cache_read_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(ge=0)


class AnthropicResponse(Envelope):
    role: Literal["assistant"]
    stop_reason: Literal[
        "end_turn", "stop_sequence", "max_tokens", "refusal", "model_context_window_exceeded"
    ]
    content: list[Block]
    usage: AnthropicUsage

    def extract(self) -> tuple[str, int, int]:
        text = ""
        if self.stop_reason in ("end_turn", "stop_sequence"):
            text = "".join(block.text for block in self.content if block.type == "text")
        counts = self.usage
        inputs = (
            counts.input_tokens
            + counts.cache_creation_input_tokens
            + counts.cache_read_input_tokens
        )
        return text, inputs, counts.output_tokens
