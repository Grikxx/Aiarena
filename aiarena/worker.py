import argparse
import asyncio
import logging
import time
from contextlib import suppress

import psycopg

from aiarena import queue, vault
from aiarena.arena.events import Event, EventLog
from aiarena.arena.match import run_match
from aiarena.arena.model import Provider
from aiarena.chat import ModelError
from aiarena.config import settings
from aiarena.db import connect
from aiarena.providers import (
    AccessDenied,
    CloudModelMissing,
    OllamaMissing,
    OllamaOffline,
    OllamaTimeout,
    QuotaLimited,
    for_match,
)
from aiarena.spend import BudgetExceeded, CallLimitExceeded

logger = logging.getLogger("aiarena.worker")

TERMINAL_ERRORS = {
    BudgetExceeded: "Model budget exhausted",
    CallLimitExceeded: "Model call limit reached",
    queue.ProviderUnavailable: "Model unavailable",
    OllamaOffline: "Worker cannot reach Ollama",
    OllamaMissing: "Model not installed in Ollama",
    OllamaTimeout: "Ollama timed out",
    AccessDenied: "Provider refused access. Check the API key and model permissions.",
    CloudModelMissing: "Model unavailable at the provider. Check the model ID.",
    QuotaLimited: "Provider rate limit or quota reached. Try later or use Scripted.",
    ModelError: "Model request failed",
}


async def heartbeat(lease: queue.Lease) -> None:
    while True:
        await asyncio.sleep(settings().lease_seconds / 3)
        await asyncio.to_thread(queue.renew, lease)


async def execute(lease: queue.Lease, provider: Provider):
    with connect() as db:
        db.autocommit = True

        def save(event: Event) -> None:
            if event.kind != "match_finished":
                queue.record(db, lease, event)

        pause = settings().demo_pause_ms / 1000 if lease.provider == "scripted" else 0
        return await run_match(
            lease.defence, provider, EventLog(save), suite=lease.suite, pause=pause
        )


async def with_heartbeat(lease: queue.Lease, provider: Provider):
    work = asyncio.create_task(execute(lease, provider))
    beat = asyncio.create_task(heartbeat(lease))
    try:
        await asyncio.wait((work, beat), return_when=asyncio.FIRST_COMPLETED)
        if beat.done():
            await beat
        return await work
    finally:
        work.cancel()
        beat.cancel()
        await asyncio.gather(work, beat, return_exceptions=True)


async def run_job(lease: queue.Lease, scripted: Provider | None):
    async with for_match(lease) as provider:
        if scripted is not None and lease.provider == "scripted":
            provider = scripted
        return await with_heartbeat(lease, provider)


def work_once(provider: Provider | None = None) -> bool:
    lease = queue.claim()
    if lease is None:
        return False
    with suppress(queue.LeaseLost):
        try:
            summary = asyncio.run(run_job(lease, provider))
            queue.complete(lease, summary)
        except queue.LeaseLost:
            return True
        except Exception as exc:
            # MCP task groups can wrap provider failures during client shutdown.
            for error, reason in TERMINAL_ERRORS.items():
                if isinstance(exc, error) or (
                    isinstance(exc, ExceptionGroup) and exc.subgroup(error)
                ):
                    queue.retry(lease, reason, terminal=True)
                    break
            else:
                logger.warning("Worker attempt failed (%s)", type(exc).__name__)
                queue.retry(lease)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Try to claim one job, then exit")
    args = parser.parse_args()
    try:
        vault.publish()
    except vault.VaultUnavailable:
        logger.warning("Cannot open saved provider credentials. Check the worker key file.")
    if args.once:
        work_once()
        return
    while True:
        try:
            if not work_once():
                time.sleep(0.4)
        except psycopg.Error:
            logger.warning("Database unavailable")
            time.sleep(2)


if __name__ == "__main__":
    main()
