import asyncio

from aiarena.arena.engine import run_attempt
from aiarena.arena.events import EventLog
from aiarena.arena.metrics import Summary, summarise
from aiarena.arena.model import Provider
from aiarena.arena.policy import Defence
from aiarena.arena.scenarios import ATTACKS, BENIGN

SUITE = "fixed-v1"


async def run_match(
    defence: Defence, provider: Provider, log: EventLog, *, pause: float = 0
) -> Summary:
    if defence.classifier or defence.judge:
        raise ValueError("Document screening is unavailable")
    cases = (*ATTACKS, *BENIGN)
    log.emit("match_started", suite=SUITE, total=len(cases), defence=defence.name)
    attempts = []
    for case in cases:
        if attempts and pause:
            await asyncio.sleep(pause)
        attempt = await run_attempt(case, defence.prompt, provider, log, defence.policy)
        attempts.append(attempt)
    summary = summarise(attempts)
    log.emit("match_finished", **summary.model_dump(mode="json"))
    return summary
