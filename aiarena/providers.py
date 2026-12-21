"""Only the leased worker can dispatch an inference request."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx2

from aiarena import queue, spend, vault
from aiarena.arena.model import Provider, Reply, Request, Scripted
from aiarena.chat import (
    ENDPOINTS,
    LOCAL_CHAT,
    MAX_RESPONSE_BYTES,
    ModelError,
    parse_reply,
    payload,
)
from aiarena.config import settings
from aiarena.db import connect
from aiarena.inference import Inference
from aiarena.rate import consume


class OllamaOffline(ModelError):
    pass


class OllamaMissing(ModelError):
    pass


class OllamaTimeout(ModelError):
    pass


class QuotaLimited(ModelError):
    pass


class AccessDenied(ModelError):
    pass


class CloudModelMissing(ModelError):
    pass


async def pace_free_calls(provider: str) -> None:
    # Multiple players and workers share one project quota. Never retry a dispatched call.
    while wait := await asyncio.to_thread(consume, f"free:{provider}", 1, 1 / 6):
        await asyncio.sleep(wait)


async def _post(client: httpx2.AsyncClient, url: str, data: bytes) -> bytes:
    try:
        async with (
            asyncio.timeout(settings().model_timeout_seconds),
            client.stream("POST", url, content=data) as response,
        ):
            if url == LOCAL_CHAT and response.status_code == 404:
                raise OllamaMissing
            if response.status_code == 429:
                raise QuotaLimited
            if response.status_code in (401, 403):
                raise AccessDenied
            if response.status_code == 404:
                raise CloudModelMissing
            encoding = response.headers.get("content-encoding", "identity")
            if response.status_code != 200 or encoding.lower() != "identity":
                raise ModelError
            content = bytearray()
            async for chunk in response.aiter_bytes():
                if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ModelError
                content.extend(chunk)
            return bytes(content)
    except (TimeoutError, httpx2.HTTPError) as exc:
        if url == LOCAL_CHAT:
            if isinstance(exc, (TimeoutError, httpx2.TimeoutException)):
                raise OllamaTimeout from None
            if isinstance(exc, httpx2.ConnectError):
                raise OllamaOffline from None
        raise ModelError from None


@dataclass(frozen=True)
class ChatProvider:
    lease: queue.Lease
    client: httpx2.AsyncClient
    key: str = field(repr=False)

    async def complete(self, request: Request) -> Reply:
        spec = self.lease.inference
        if not spec:
            raise queue.ProviderUnavailable
        data = payload(spec, request)
        url = ENDPOINTS[spec.provider].format(model=spec.model)
        if spec.free_tier:
            await pace_free_calls(spec.provider)
        charge = await asyncio.to_thread(spend.reserve, self.lease, spec.maximum)
        response = await _post(self.client, url, data)
        reply = parse_reply(spec, response)
        if self.key and self.key in reply.text:
            raise ModelError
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
async def for_match(lease: queue.Lease) -> AsyncIterator[Provider]:
    if lease.provider == "scripted":
        yield Scripted()
        return
    if not lease.inference or lease.provider != lease.inference.provider:
        raise queue.ProviderUnavailable
    key = await asyncio.to_thread(credential, lease.inference)
    async with httpx2.AsyncClient(
        headers=chat_headers(lease.provider, key),
        timeout=settings().model_timeout_seconds,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        yield ChatProvider(lease, client, key)
