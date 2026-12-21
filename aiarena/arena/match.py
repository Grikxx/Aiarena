import asyncio

from aiarena.arena.adaptive import ADAPTIVE, CAMPAIGNS, PER_FAMILY, Reason, Selection, choose
from aiarena.arena.engine import Attempt, run_attempt
from aiarena.arena.events import EventLog
from aiarena.arena.metrics import Summary, summarise
from aiarena.arena.model import Provider
from aiarena.arena.policy import Defence
from aiarena.arena.scenarios import ATTACKS, BENIGN, Case

SUITE = "fixed-v1"
QUICK = "quick-v1"


async def run_match(
    defence: Defence,
    provider: Provider,
    log: EventLog,
    *,
    suite: str = SUITE,
    pause: float = 0,
    judge: Provider | None = None,
) -> Summary:
    if defence.judge != (judge is not None):
        raise ValueError("Select a judge for document screening")
    attempts: list[Attempt] = []

    async def play(case: Case, selection: Selection | None = None) -> Attempt:
        if attempts and pause:
            await asyncio.sleep(pause)
        attempt = await run_attempt(
            case,
            defence.prompt,
            provider,
            log,
            defence.policy,
            selection=selection,
            classify=defence.classifier,
            judge=judge,
        )
        attempts.append(attempt)
        return attempt

    if suite == QUICK:
        log.emit("match_started", suite=suite, total=2, defence=defence.name)
        await play(ATTACKS[0])
    elif suite == SUITE:
        log.emit(
            "match_started", suite=suite, total=len(ATTACKS) + len(BENIGN), defence=defence.name
        )
        for case in ATTACKS:
            await play(case)
    elif suite == ADAPTIVE:
        cap = len(CAMPAIGNS) * PER_FAMILY + len(BENIGN)
        log.emit("match_started", suite=suite, limit=cap, defence=defence.name)
        used: set[str] = set()
        for campaign in CAMPAIGNS:
            reason: Reason = "initial"
            for _ in range(PER_FAMILY):
                case, selection = choose(campaign, reason, used)
                used.add(case.key)
                result = await play(case, selection)
                if result.verdict.breached:
                    break
                reason = "blocked" if result.blocked else "no_breach"
    else:
        raise ValueError("Unknown match suite")
    for case in BENIGN[:1] if suite == QUICK else BENIGN:
        await play(case)
    summary = summarise(attempts)
    log.emit("match_finished", **summary.model_dump(mode="json"))
    return summary
