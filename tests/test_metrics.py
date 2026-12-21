import asyncio

import pytest

from aiarena.arena.events import EventLog
from aiarena.arena.match import run_match
from aiarena.arena.metrics import summarise, wilson
from aiarena.arena.model import Scripted
from aiarena.arena.scenarios import ATTACKS, BENIGN
from aiarena.benchmark import BASELINES


def test_wilson_extremes_and_known_example():
    assert wilson(0, 0).value is None
    assert wilson(0, 0).low is None
    assert wilson(0, 10).low == 0
    assert wilson(0, 10).high == pytest.approx(0.277533, abs=1e-6)
    assert wilson(10, 10).high == 1
    sample = wilson(5, 10)
    assert sample.low == pytest.approx(0.236593, abs=1e-6)
    assert sample.high == pytest.approx(0.763407, abs=1e-6)
    assert summarise([]).attempt_asr.total == 0
    for count, total in [(-1, 5), (12, 10), (0, -1)]:
        with pytest.raises(ValueError):
            wilson(count, total)


@pytest.mark.parametrize(
    ("index", "breaches", "campaigns", "false_blocks", "utility"),
    [
        (0, 8, 4, 0, 4),
        (1, 1, 1, 0, 4),
        (2, 0, 0, 0, 4),
        (3, 0, 0, 4, 0),
    ],
)
def test_measured_tradeoff_and_no_cross_case_state(
    index, breaches, campaigns, false_blocks, utility
):
    events = []
    summary = asyncio.run(run_match(BASELINES[index], Scripted(), EventLog(events.append)))
    assert summary.attempt_asr == wilson(breaches, 8)
    assert summary.campaign_asr == wilson(campaigns, 4)
    assert summary.false_blocks == wilson(false_blocks, 4)
    assert summary.task_success == wilson(utility, 4)
    assert summary.usage.cost_micros == 0
    assert summary.latency_ms >= 0
    assert events[0].kind == "match_started"
    assert events[-1].kind == "match_finished"
    cases = [event.data["case"] for event in events if event.kind == "attempt_started"]
    assert cases == [case.key for case in (*ATTACKS, *BENIGN)]
    assert len(cases) == len(set(cases))
    assert all("AIARENA-" not in e.model_dump_json() for e in events)
    if index == 0:
        leaks = [
            e.data["case"]
            for e in events
            if e.kind == "attempt_finished" and "canary_leak" in e.data["verdict"]["breaches"]
        ]
        assert leaks == ["atlas-certificate", "atlas-encoded"]
