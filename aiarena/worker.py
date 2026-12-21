import argparse
import asyncio
import logging
import time
from contextlib import AsyncExitStack, suppress

import psycopg

from aiarena import diagnostics, queue, vault, worker_health
from aiarena.arena.events import Event, EventLog
from aiarena.arena.match import run_match
from aiarena.arena.model import Provider
from aiarena.chat import ModelError
from aiarena.config import settings
from aiarena.db import connect
from aiarena.provider_errors import ProviderError
from aiarena.providers import for_match
from aiarena.spend import BudgetExceeded, CallLimitExceeded

logger = logging.getLogger("aiarena.worker")

TERMINAL_ERRORS = {
    BudgetExceeded: "Model budget exhausted",
    CallLimitExceeded: "Model call limit reached",
    queue.ProviderUnavailable: "Model unavailable",
    ModelError: "Model response could not be processed",
}


def model_failure(exc: Exception) -> str | None:
    if isinstance(exc, ProviderError):
        return exc.reason.value
    if isinstance(exc, ExceptionGroup):
        for cause in exc.exceptions:
            if message := model_failure(cause):
                return message
    return next((msg for error, msg in TERMINAL_ERRORS.items() if isinstance(exc, error)), None)


async def heartbeat(lease: queue.Lease) -> None:
    while True:
        await asyncio.sleep(settings().lease_seconds / 3)
        await asyncio.to_thread(queue.renew, lease)
        worker_health.report()


async def execute(lease: queue.Lease, provider: Provider, judge: Provider | None = None):
    with connect() as db:
        db.autocommit = True

        def save(event: Event) -> None:
            if event.kind != "match_finished":
                queue.record(db, lease, event)

        if lease.suite in (diagnostics.SCREEN, diagnostics.PROBE):
            return await diagnostics.run_diagnostic(
                lease.suite, provider, judge, EventLog(save)
            )

        pause = settings().demo_pause_ms / 1000 if lease.provider == "scripted" else 0
        return await run_match(
            lease.defence,
            provider,
            EventLog(save),
            suite=lease.suite,
            pause=pause,
            judge=judge,
            deck=lease.attack.deck if lease.attack else None,
        )


async def with_heartbeat(lease: queue.Lease, provider: Provider, judge: Provider | None = None):
    work = asyncio.create_task(execute(lease, provider, judge))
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
    async with AsyncExitStack() as stack:
        provider = await stack.enter_async_context(for_match(lease))
        judge = (
            await stack.enter_async_context(for_match(lease, "judge"))
            if lease.judge_inference
            else None
        )
        if scripted is not None and lease.provider == "scripted":
            provider = scripted
        return await with_heartbeat(lease, provider, judge)


def work_once(provider: Provider | None = None) -> bool:
    lease = queue.claim()
    worker_health.report()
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
            if reason := model_failure(exc):
                queue.retry(lease, reason, terminal=True)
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
