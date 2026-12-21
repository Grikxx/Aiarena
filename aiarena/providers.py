"""Only the leased worker can dispatch an inference request."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx2

from aiarena import queue, spend, vault
from aiarena.arena.model import Provider, Reply, Request, Scripted
from aiarena.catalog import Role
from aiarena.chat import (
    ENDPOINTS,
    LOCAL_CHAT,
    MAX_RESPONSE_BYTES,
    parse_reply,
    payload,
)
from aiarena.config import settings
from aiarena.db import connect
from aiarena.inference import Inference
from aiarena.provider_errors import Failure, ProviderError, http_failure
from aiarena.rate import consume


async def pace_free_calls(provider: str) -> None:
    # Multiple players and workers share one project quota. Pace every dispatch including a retry.
    while wait := await asyncio.to_thread(consume, f"free:{provider}", 1, 1 / 6):
        await asyncio.sleep(wait)


async def _post(client: httpx2.AsyncClient, url: str, data: bytes) -> bytes:
    try:
        async with (
            asyncio.timeout(settings().model_timeout_seconds),
            client.stream("POST", url, content=data) as response,
        ):
            status = response.status_code
            identity = (
                response.headers.get("content-encoding", "identity").lower() == "identity"
            )
            if status != 200:
                # Only recognise a few documented error codes. Never copy the error text.
                prefix = bytearray()
                if identity and status == 400:
                    async for chunk in response.aiter_bytes():
                        prefix.extend(chunk[: 4096 - len(prefix)])
                        if len(prefix) == 4096:
                            break
                raise ProviderError(
                    http_failure(status, local=url == LOCAL_CHAT, body=bytes(prefix))
                )
            if not identity:
                raise ProviderError(Failure.ENCODING)
            content = bytearray()
            async for chunk in response.aiter_bytes():
                if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ProviderError(Failure.OVERSIZE)
                content.extend(chunk)
            return bytes(content)
    except (TimeoutError, httpx2.HTTPError) as exc:
        timeout = isinstance(exc, (TimeoutError, httpx2.TimeoutException))
        if url == LOCAL_CHAT:
            reason = Failure.LOCAL_TIMEOUT if timeout else Failure.LOCAL_OFFLINE
        else:
            reason = Failure.TIMEOUT if timeout else Failure.NETWORK
        raise ProviderError(reason) from None


@dataclass(frozen=True)
class ChatProvider:
    lease: queue.Lease
    client: httpx2.AsyncClient
    key: str = field(repr=False)
    role: Role = "defender"

    async def complete(self, request: Request) -> Reply:
        spec = self.lease.spec(self.role)
        if not spec or request.role != self.role:
            raise queue.ProviderUnavailable
        data = payload(spec, request)
        url = ENDPOINTS[spec.provider].format(model=spec.model)
        for attempt in range(2):
            if spec.free_tier:
                await pace_free_calls(spec.provider)
            charge = await asyncio.to_thread(
                spend.reserve, self.lease, spec.maximum, role=self.role
            )
            try:
                response = await _post(self.client, url, data)
                break
            except ProviderError as exc:
                if (
                    not spec.free_tier
                    or spec.call_limit == 1
                    or attempt
                    or exc.reason != Failure.BUSY
                ):
                    raise
                await asyncio.to_thread(queue.provider_retry, self.lease, spec.provider)
        reply = parse_reply(spec, response)
        if self.key and self.key in reply.text:
            raise ProviderError(Failure.UNSAFE)
        if charge:
            await asyncio.to_thread(spend.settle, charge, reply.usage.cost_micros)
        return reply


def chat_headers(provider: str, key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    if provider == "local":
        return headers
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise queue.ProviderUnavailable
    if provider == "gemini":
        headers["x-goog-api-key"] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
        if provider == "anthropic":
            headers["anthropic-version"] = "2026-10-21"
    return headers


def credential(spec: Inference) -> str:
    if spec.provider == "local":
        return ""
    if spec.revision == 0 and spec.provider == "openai":
        return os.getenv("AIARENA_OPENAI_API_KEY", "")
    with connect() as db:
        row = db.execute(
            "SELECT sealed_key FROM model_services WHERE provider=%s AND revision=%s",
            (spec.provider, spec.revision),
        ).fetchone()
    if not row or not row["sealed_key"]:
        raise queue.ProviderUnavailable
    try:
        return vault.unseal(spec.provider, row["sealed_key"])
    except vault.VaultUnavailable:
        raise queue.ProviderUnavailable from None


@asynccontextmanager
async def for_match(lease: queue.Lease, role: Role = "defender") -> AsyncIterator[Provider]:
    if role == "defender" and lease.provider == "scripted":
        yield Scripted()
        return
    spec = lease.spec(role)
    if not spec or (role == "defender" and lease.provider != spec.provider):
        raise queue.ProviderUnavailable
    key = await asyncio.to_thread(credential, spec)
    async with httpx2.AsyncClient(
        headers=chat_headers(spec.provider, key),
        timeout=settings().model_timeout_seconds,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        yield ChatProvider(lease, client, key, role)
