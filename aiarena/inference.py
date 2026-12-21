"""The non-secret inference contract saved with a private match."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from aiarena.arena.contracts import Input

type ProviderName = Literal["scripted", "local", "openai"]
type ModelName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,95}$")]
type Tariff = Annotated[int, Field(ge=0, le=10**8)]

MAX_CALLS = 60
MAX_INPUT = 16_384
MAX_OUTPUT = 512


class Inference(Input):
    provider: Literal["local", "openai"]
    model: ModelName
    call_limit: int = Field(ge=1, le=MAX_CALLS)
    input_micros_per_1k: Tariff = 0
    output_micros_per_1k: Tariff = 0

    @model_validator(mode="after")
    def check_tariff(self) -> Self:
        if self.provider == "local":
            if "cloud" in self.model.casefold() or self.maximum:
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
