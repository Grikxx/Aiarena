"""Read the active service menu without loading any stored credential."""

from typing import Annotated, Literal, get_args

from pydantic import Field

from aiarena.arena.contracts import Input
from aiarena.config import settings
from aiarena.inference import MAX_CALLS, Inference, ModelProvider, ModelTerms

type Role = Literal["defender", "judge"]
PROVIDERS = get_args(ModelProvider.__value__)


class Limits(Input):
    run_budget_micros: int = Field(ge=0, le=10**10)
    daily_spend_micros: int = Field(ge=0, le=10**12)
    model_call_limit: int = Field(ge=1, le=MAX_CALLS)


class Options(Input):
    enabled: bool = False
    share: bool = False
    shared_with: list[Annotated[str, Field(pattern=r"^[a-z0-9_]{3,28}$")]] = Field(
        default_factory=list, max_length=500
    )
    free_tier: bool = False
    defender: ModelTerms | None = None
    judge: ModelTerms | None = None


class Service(Options):
    provider: ModelProvider
    revision: int = 0
    key_saved: bool = False
    environment: bool = False

    def spec(self, role: Role, limits: Limits) -> Inference | None:
        terms = self.defender if role == "defender" else self.judge
        if not terms:
            return None
        return Inference(
            **terms.model_dump(),
            provider=self.provider,
            call_limit=limits.model_call_limit,
            revision=self.revision,
            free_tier=self.free_tier,
        )


class Catalog(Input):
    limits: Limits
    revision: int
    vault_ready: bool
    services: dict[str, Service]

    def available(
        self, role: Role, *, admin: bool, username: str | None = None
    ) -> dict[str, Inference]:
        result = {}
        ceiling = min(self.limits.run_budget_micros, self.limits.daily_spend_micros)
        for name, service in self.services.items():
            if not service.enabled or not (
                admin or service.share or username in service.shared_with
            ):
                continue
            spec = service.spec(role, self.limits)
            if spec and spec.maximum <= ceiling:
                result[name] = spec
        return result


def catalog(db, *, lock: bool = False) -> Catalog:
    # A call reservation and an admin edit are ordered by this same row lock.
    row = db.execute(
        "SELECT limits, revision, worker_public_key IS NOT NULL AS ready FROM arena_controls"
        + (" FOR SHARE" if lock else "")
    ).fetchone()
    cfg = settings()
    limits = Limits.model_validate(
        row["limits"] or cfg.model_dump(include=set(Limits.model_fields))
    )
    services = {name: Service(provider=name) for name in PROVIDERS}
    for name, spec in cfg.model_copy(update=limits.model_dump()).models().items():
        services[name] = Service(
            provider=name,
            environment=True,
            enabled=True,
            share=True,
            judge=ModelTerms(model=spec.model) if name == "local" else None,
            defender=ModelTerms.model_validate(
                spec.model_dump(include=set(ModelTerms.model_fields))
            ),
        )
    for saved in db.execute(
        """SELECT provider, revision, options, sealed_key IS NOT NULL AS key_saved
           FROM model_services"""
    ):
        options = saved.pop("options")
        services[saved["provider"]] = Service(**saved, **options)
    return Catalog(
        limits=limits, revision=row["revision"], vault_ready=row["ready"], services=services
    )
