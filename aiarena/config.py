from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from aiarena.inference import MAX_CALLS, Inference, ModelName, Tariff


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AIARENA_", frozen=True, hide_input_in_errors=True, env_ignore_empty=True
    )

    demo_pause_ms: int = Field(default=0, ge=0, le=2000)
    secure_cookies: bool = False
    session_seconds: int = Field(default=86_400, ge=60, le=2_592_000)
    daily_quota: int = Field(default=30, ge=0, le=10_000)
    daily_spend_micros: int = Field(default=0, ge=0, le=10**12)
    run_budget_micros: int = Field(default=0, ge=0, le=10**10)
    lease_seconds: int = Field(default=60, ge=3, le=3600)
    max_tries: int = Field(default=3, ge=1, le=10)
    local_model: ModelName | None = None
    openai_model: ModelName | None = None
    openai_input_micros_per_1k: Tariff = 0
    openai_output_micros_per_1k: Tariff = 0
    model_call_limit: int = Field(default=MAX_CALLS, ge=1, le=MAX_CALLS)
    model_timeout_seconds: int = Field(default=45, ge=1, le=180)

    def models(self) -> dict[str, Inference]:
        choices = {}
        if self.local_model and "cloud" not in self.local_model.casefold():
            choices["local"] = Inference(
                provider="local", model=self.local_model, call_limit=self.model_call_limit
            )
        if (
            self.openai_model
            and self.openai_input_micros_per_1k
            and self.openai_output_micros_per_1k
        ):
            paid = Inference(
                provider="openai",
                model=self.openai_model,
                call_limit=self.model_call_limit,
                input_micros_per_1k=self.openai_input_micros_per_1k,
                output_micros_per_1k=self.openai_output_micros_per_1k,
            )
            if paid.maximum <= min(self.run_budget_micros, self.daily_spend_micros):
                choices["openai"] = paid
        return choices


@lru_cache
def settings() -> Settings:
    return Settings()
