from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AIARENA_", frozen=True, hide_input_in_errors=True
    )

    demo_pause_ms: int = Field(default=0, ge=0, le=2000)
    secure_cookies: bool = False
    session_seconds: int = Field(default=86_400, ge=60, le=2_592_000)
    daily_quota: int = Field(default=30, ge=0, le=10_000)
    daily_spend_micros: int = Field(default=0, ge=0, le=10**12)
    run_budget_micros: int = Field(default=0, ge=0, le=10**10)
    lease_seconds: int = Field(default=60, ge=3, le=3600)
    max_tries: int = Field(default=3, ge=1, le=10)


@lru_cache
def settings() -> Settings:
    return Settings()
