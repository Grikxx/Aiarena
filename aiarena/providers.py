"""Only the leased worker can dispatch an inference request."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx2

from aiarena import queue, spend
from aiarena.arena.model import Provider, Reply, Request, Scripted
from aiarena.chat import (
    LOCAL_CHAT,
    MAX_RESPONSE_BYTES,
    OPENAI_CHAT,
    ModelError,
    parse_reply,
    payload,
)
from aiarena.config import settings


async def _post(client: httpx2.AsyncClient, url: str, data: bytes) -> bytes:
    try:
        async with (
            asyncio.timeout(settings().model_timeout_seconds),
            client.stream("POST", url, content=data) as response,
        ):
            encoding = response.headers.get("content-encoding", "identity")
            if response.status_code != 200 or encoding.lower() != "identity":
                raise ModelError
            content = bytearray()
            async for chunk in response.aiter_bytes():
                if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise ModelError
                content.extend(chunk)
            return bytes(content)
    except TimeoutError, httpx2.HTTPError:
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
        url = LOCAL_CHAT if spec.provider == "local" else OPENAI_CHAT
        charge = await asyncio.to_thread(spend.reserve, self.lease, spec.maximum)
        response = await _post(self.client, url, data)
        reply = parse_reply(spec, response)
        if self.key and self.key in reply.text:
            raise ModelError
        if charge:
            await asyncio.to_thread(spend.settle, charge, reply.usage.cost_micros)
        return reply


@asynccontextmanager
async def for_match(lease: queue.Lease) -> AsyncIterator[Provider]:
    if lease.provider == "scripted":
        yield Scripted()
        return
    cfg = settings()
    if not lease.inference or cfg.models().get(lease.provider) != lease.inference:
        raise queue.ProviderUnavailable
    headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    key = ""
    if lease.provider == "openai":
        key = os.getenv("AIARENA_OPENAI_API_KEY", "")
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise queue.ProviderUnavailable
        headers["Authorization"] = f"Bearer {key}"
    async with httpx2.AsyncClient(
        headers=headers,
        timeout=cfg.model_timeout_seconds,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        yield ChatProvider(lease, client, key)
