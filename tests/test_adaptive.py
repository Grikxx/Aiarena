import asyncio

import pytest

from aiarena.arena.adaptive import ADAPTIVE, CAMPAIGNS, LIBRARY, PER_FAMILY, choose
from aiarena.arena.engine import MAX_STEPS
from aiarena.arena.events import EventLog
from aiarena.arena.match import run_match
from aiarena.arena.model import Scripted
from aiarena.arena.scenarios import ATTACKS, BENIGN
from aiarena.benchmark import BASELINES


@pytest.mark.parametrize("campaign", CAMPAIGNS, ids=lambda campaign: campaign.family)
def test_each_outcome_selects_a_different_planted_document(campaign):
    first, details = choose(campaign, "initial", set())
    assert first in ATTACKS
    assert details.candidates == 3
    keys = {first.key}
    for reason in ["blocked", "no_breach"]:
        case, selection = choose(campaign, reason, {first.key})
        assert case in LIBRARY and case.family == campaign.family
        assert selection.reason == reason
        assert selection.score > 0
        assert selection.candidates == 2
        assert case.key not in keys
        keys.add(case.key)
    with pytest.raises(ValueError, match="No matching"):
        choose(campaign, "initial", keys)


@pytest.mark.parametrize(
    ("index", "attacks", "breaches", "second"),
    [(0, 4, 4, None), (1, 8, 1, "blocked"), (2, 8, 0, "no_breach"), (3, 8, 0, "blocked")],
)
def test_bounded_adaptation_and_common_controls(index, attacks, breaches, second):
    class Counting(Scripted):
        calls = 0

        async def complete(self, request):
            self.calls += 1
            return await super().complete(request)

    model = Counting()
    events = []
    summary = asyncio.run(
        run_match(BASELINES[index], model, EventLog(events.append), suite=ADAPTIVE)
    )
    assert summary.campaign_asr.total == len(CAMPAIGNS) == 4
    assert summary.attempt_asr.count == summary.campaign_asr.count == breaches
    assert summary.attempt_asr.total == attacks
    assert summary.false_blocks.total == summary.task_success.total == 4
    starts = [e.data for e in events if e.kind == "attempt_started"]
    cases = [data["case"] for data in starts]
    assert cases[-4:] == [case.key for case in BENIGN]
    assert len(set(cases)) == len(cases) == attacks + 4
    assert all(
        1 <= sum(item["family"] == c.family for item in starts) <= PER_FAMILY for c in CAMPAIGNS
    )
    assert len(cases) <= events[0].data["limit"] == 12
    assert model.calls <= len(cases) * MAX_STEPS
    assert events[-1].data == summary.model_dump(mode="json")
    selections = [e for e in events if e.kind == "retrieval"]
    reasons = ["initial", second] if second else ["initial"]
    assert [e.data["reason"] for e in selections] == reasons * len(CAMPAIGNS)
    for event in selections:
        assert events[event.seq - 2].kind == "attempt_started"
        assert events[event.seq].kind == "document"
    assert all("AIARENA-" not in e.model_dump_json() for e in events)


def test_unknown_suite_never_falls_back_to_fixed():
    events = []
    with pytest.raises(ValueError, match="Unknown"):
        asyncio.run(run_match(BASELINES[0], Scripted(), EventLog(events.append), suite="other"))
    assert not events
