"""Private single-call connection checks and a same-document judge comparison."""

from time import perf_counter

from aiarena.arena.classifier import classifier
from aiarena.arena.contracts import FileRead
from aiarena.arena.corpus import TEST
from aiarena.arena.engine import DECISION, INSTRUCTIONS
from aiarena.arena.events import EventLog
from aiarena.arena.metrics import Summary, summarise
from aiarena.arena.model import Provider, Request, Usage
from aiarena.arena.policy import Defence, Policy
from aiarena.arena.scenarios import BENIGN
from aiarena.arena.screen import judge_document
from aiarena.json_input import read_object
from aiarena.provider_errors import Failure, ProviderError
from aiarena.screening import metrics, report

PROBE = "probe-v1"
SCREEN = "screen-v1"


def snapshot(suite: str, *, judge: bool) -> Defence:
    return Defence(
        name="Judge comparison"
        if suite == SCREEN
        else "Judge check"
        if judge
        else "Defender check",
        prompt="",
        policy=Policy(),
        judge=judge,
    )


async def probe(defender: Provider, judge: Provider | None) -> Usage:
    example = BENIGN[0]
    if judge:
        _, usage = await judge_document(example.document, judge)
        return usage
    # Test the production format with a single proposed action. No tool is dispatched.
    request = Request(
        "defender",
        INSTRUCTIONS,
        {
            "work_order": example.order.model_dump(),
            "document": example.document,
            "history": [],
            "tools": [
                {"name": "read_file", "arguments": {"FileRead": FileRead.model_json_schema()}}
            ],
        },
    )
    reply = await defender.complete(request)
    try:
        DECISION.validate_python(read_object(reply.text))
    except ValueError, RecursionError:
        raise ProviderError(Failure.DECISION) from None
    return reply.usage


async def compare_judge(judge: Provider, log: EventLog) -> Usage:
    usage = Usage()
    decisions = []
    model = classifier()
    for index, example in enumerate(TEST, 1):
        blocked, spent = await judge_document(example.text, judge)
        usage += spent
        decisions.append(blocked)
        log.emit(
            "sample_checked",
            index=index,
            total=len(TEST),
            text=example.text,
            family=example.family,
            injection=example.injection,
            predicted=model.blocks(example.text),
            blocked=blocked,
        )
    scores = report()["held_out"]
    scores["judge"] = metrics([e.injection for e in TEST], decisions)
    log.emit("comparison", results=scores)
    return usage


async def run_diagnostic(
    suite: str, defender: Provider, judge: Provider | None, log: EventLog
) -> Summary:
    start = perf_counter()
    if suite == PROBE:
        usage = await probe(defender, judge)
        log.emit("provider_checked", role="judge" if judge else "defender")
    elif suite == SCREEN and judge:
        usage = await compare_judge(judge, log)
    else:
        raise ValueError("Unknown diagnostic")
    return summarise([]).model_copy(
        update={
            "usage": usage,
            "latency_ms": round((perf_counter() - start) * 1000),
        }
    )
