"""The non-secret inference contract saved with a private match."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from aiarena.arena.contracts import Input

type ModelProvider = Literal["local", "openai", "gemini", "anthropic", "groq", "openrouter"]
type ProviderName = Literal["scripted"] | ModelProvider
type ModelName = Annotated[
    str,
    Field(
        max_length=96,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)?(:[A-Za-z0-9._-]+)?$",
    ),
]
type Tariff = Annotated[int, Field(ge=0, le=10**8)]

MAX_CALLS = 60
MAX_INPUT = 16_384
MAX_OUTPUT = 512


class ModelTerms(Input):
    model: ModelName
    input_micros_per_1k: Tariff = 0
    output_micros_per_1k: Tariff = 0


class Inference(ModelTerms):
    provider: ModelProvider
    call_limit: int = Field(ge=1, le=MAX_CALLS)
    revision: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check_model(self) -> Self:
        name = self.model.casefold()
        if name.startswith(("sk-", "gsk_", "aiza", "aq.")) or ".." in name:
            raise ValueError("Expected a model identifier")
        if self.provider not in ("local", "groq", "openrouter") and "/" in name:
            raise ValueError("Use a plain model ID")
        if (
            ":" in name
            and self.provider != "local"
            and not (self.provider == "openrouter" and name.endswith(":free"))
        ):
            raise ValueError("Unsupported model suffix")
        if "search" in name or "compound" in name or name.startswith("perplexity/"):
            raise ValueError("Use a text-only chat model without online tools")
        if self.provider == "local":
            if "cloud" in name or self.maximum:
                raise ValueError("Choose a local model with no API tariff")
        elif not (self.input_micros_per_1k and self.output_micros_per_1k):
            raise ValueError("Both token prices are required")
        return self

    def cost(self, inputs: int, outputs: int) -> int:
        amount = inputs * self.input_micros_per_1k + outputs * self.output_micros_per_1k
        return (amount + 999) // 1000

    @property
    def maximum(self) -> int:
        return self.cost(MAX_INPUT, MAX_OUTPUT)
