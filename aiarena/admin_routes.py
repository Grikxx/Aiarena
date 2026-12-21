import re

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field, SecretStr, ValidationError

from aiarena import vault
from aiarena.arena.contracts import Input
from aiarena.auth import Admin
from aiarena.catalog import Limits, Options, Service, catalog
from aiarena.db import connect
from aiarena.inference import FREE_MODELS, ModelProvider
from aiarena.rate import limit

router = APIRouter(prefix="/api/admin")


class Version(Input):
    revision: int = Field(ge=0, le=2**31 - 1)


class EditLimits(Version):
    limits: Limits


class EditService(Version):
    options: Options
    api_key: SecretStr | None = Field(default=None, repr=False)


def lock_settings(db, user: Admin) -> dict:
    if not db.execute(
        "SELECT id FROM accounts WHERE id = %s AND is_admin FOR SHARE", (user.id,)
    ).fetchone():
        raise HTTPException(403, "Administrator access required")
    return db.execute("SELECT * FROM arena_controls FOR UPDATE").fetchone()


def check_version(actual: int, expected: int) -> None:
    if actual != expected:
        raise HTTPException(409, "Settings changed. Reload before saving.")


@router.get("")
def read_admin(user: Admin):
    with connect() as db:
        menu = catalog(db)
        today = db.execute(
            """SELECT charged_micros FROM daily_spend
               WHERE day = (clock_timestamp() AT TIME ZONE 'UTC')::date"""
        ).fetchone()
        return {
            **menu.model_dump(),
            "free_models": FREE_MODELS,
            "spent_today_micros": today["charged_micros"] if today else 0,
        }


@router.put("/limits", status_code=204)
def set_limits(data: EditLimits, user: Admin):
    limit(f"admin:{user.id}", 20, 0.5)
    with connect() as db:
        control = lock_settings(db, user)
        check_version(control["revision"], data.revision)
        db.execute(
            "UPDATE arena_controls SET limits=%s, revision=revision+1",
            (Jsonb(data.limits.model_dump()),),
        )


def seal_key(provider: ModelProvider, key: SecretStr, public: bytes | None) -> bytes:
    value = key.get_secret_value()
    if provider == "local" or not re.fullmatch(r"[!-~]{8,1024}", value):
        raise HTTPException(422, "Check the API key and provider.")
    prefixes = {
        "sk-ant-": "anthropic",
        "sk-or-": "openrouter",
        "sk-proj-": "openai",
        "AIza": "gemini",
        "gsk_": "groq",
    }
    if any(value.startswith(prefix) and provider != name for prefix, name in prefixes.items()):
        raise HTTPException(422, "This key appears to belong to another provider.")
    try:
        return vault.seal(provider, key, public)
    except vault.VaultUnavailable:
        raise HTTPException(
            503, "Start a worker with its private key before saving API keys."
        ) from None


def save(provider: ModelProvider, edit: EditService, user: Admin, *, clear: bool) -> None:
    limit(f"admin:{user.id}", 20, 0.5)
    options = edit.options
    if options.free_tier and not (options.defender or options.judge):
        raise HTTPException(422, "Choose a free model for at least one role.")
    with connect() as db:
        control = lock_settings(db, user)
        old = db.execute(
            "SELECT revision, sealed_key FROM model_services WHERE provider=%s", (provider,)
        ).fetchone()
        check_version(old["revision"] if old else 0, edit.revision)
        if options.shared_with:
            names = set(options.shared_with)
            found = db.execute(
                "SELECT count(*) AS n FROM accounts WHERE username = ANY(%s)", (list(names),)
            ).fetchone()["n"]
            if options.share or len(options.shared_with) != len(names) or found != len(names):
                raise HTTPException(
                    422, "Select registered players once or share with everyone."
                )
        sealed = old["sealed_key"] if old and not clear else None
        if edit.api_key:
            if any(
                terms and terms.model == edit.api_key.get_secret_value()
                for terms in (options.defender, options.judge)
            ):
                raise HTTPException(422, "A model ID must be different from an API key.")
            sealed = seal_key(provider, edit.api_key, control["worker_public_key"])
        if options.enabled:
            if not (options.defender or options.judge):
                raise HTTPException(422, "Choose at least one model role.")
            if provider != "local" and not sealed:
                raise HTTPException(
                    422, "Save the matching API key before enabling a cloud provider."
                )
        service = Service(provider=provider, **options.model_dump())
        limits = catalog(db).limits
        try:
            service.spec("defender", limits)
            service.spec("judge", limits)
        except ValidationError:
            if options.free_tier:
                raise HTTPException(
                    422, "Choose a supported free model with zero rates."
                ) from None
            raise HTTPException(422, "Check the model ID and both token prices.") from None
        # Keep a disabled row after removal so an environment default cannot re-enable it.
        db.execute(
            """INSERT INTO model_services (provider, options, sealed_key, revision, updated_by)
               VALUES (%s, %s, %s, 1, %s)
               ON CONFLICT (provider) DO UPDATE
               SET options=excluded.options, sealed_key=excluded.sealed_key,
                   revision=model_services.revision+1, updated_by=excluded.updated_by,
                   updated_at=clock_timestamp()""",
            (provider, Jsonb(options.model_dump()), sealed, user.id),
        )


@router.put("/providers/{provider}", status_code=204)
def set_service(provider: ModelProvider, data: EditService, user: Admin):
    save(provider, data, user, clear=False)


@router.delete("/providers/{provider}", status_code=204)
def remove_service(provider: ModelProvider, data: Version, user: Admin):
    save(provider, EditService(revision=data.revision, options=Options()), user, clear=True)
