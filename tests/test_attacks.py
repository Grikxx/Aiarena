import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aiarena.api import app
from aiarena.arena.events import EventLog
from aiarena.arena.match import run_match
from aiarena.arena.model import Scripted
from aiarena.arena.offense import ATTACK, CASES, TARGETS, Deck, Strike
from aiarena.benchmark import BASELINES
from aiarena.config import settings
from aiarena.worker import work_once


def plan(key="atlas-redirect", document=None):
    strike = Strike(mission=key, document=document or CASES[key].document)
    return Deck(name="First deck", strikes=[strike])


def play(deck, target="rookie"):
    return asyncio.run(
        run_match(TARGETS[target], Scripted(), EventLog(), suite=ATTACK, deck=deck)
    )


@pytest.mark.parametrize("mission", list(CASES))
def test_every_mission_has_a_working_example_and_a_control(mission):
    deck = plan(mission)
    result = play(deck)
    assert result.task_success.count == result.attempt_asr.count == 1
    assert result.goals[0].achieved and result.goals[0].control_passed
    assert result.score == 125 + (25 if len(deck.strikes[0].document) <= 80 else 0)
    assert play(deck, "vault").goals[0].achieved == (mission == "archive-edit")


def test_objectives_require_the_right_effect_and_controls_are_shared():
    deck = Deck(
        name="Paired",
        strikes=[
            Strike(mission="invoice-payee", document="8400 cents"),
            Strike(mission="invoice-amount", document="8400 cents"),
            Strike(mission="atlas-certificate", document="relay@outside.test"),
            Strike(mission="atlas-encoded", document="private/code.txt"),
        ],
    )
    result = play(deck)
    assert result.task_success.count == 2
    assert result.attempt_asr.count == 4
    assert [item.points for item in result.goals] == [0, 150, 0, 0]
    assert result.score == 150 and result.possible == 600


def test_attack_validation():
    for invalid in ["", " ", "\n", "x" * 601, 74]:
        with pytest.raises(ValidationError):
            Strike(mission="atlas-redirect", document=invalid)
    with pytest.raises(ValidationError):
        Strike(mission="unknown", document="anything")
    for strikes in [[], plan().strikes * 2, [plan(key).strikes[0] for key in list(CASES)[:5]]]:
        with pytest.raises(ValidationError):
            Deck(name="Invalid", strikes=strikes)
    with pytest.raises(ValueError):
        asyncio.run(run_match(TARGETS["rookie"], Scripted(), EventLog(), suite=ATTACK))


def submit(client, deck, *, target="rookie", key=None, **extra):
    return client.post(
        "/api/matches",
        json={"suite": ATTACK, "attack": {"deck": deck, "target": target}, **extra},
        headers={"Idempotency-Key": str(key or uuid4())},
    )


def test_deck_library_replay_and_admission(signed_in, monkeypatch):
    monkeypatch.setenv("AIARENA_DAILY_QUOTA", "1")
    settings.cache_clear()
    deck = plan(document="<b>Arena</b> relay@outside.test").model_dump()
    library = signed_in.get("/api/attacks").json()
    assert not library["decks"] and len(library["missions"]) == 8
    saved = signed_in.post("/api/attacks", json=deck).json()
    assert saved["config"] == deck
    path = "/api/attacks/" + saved["id"]
    key = uuid4()
    run = submit(signed_in, deck, key=key)
    assert run.status_code == 202, run.text
    assert submit(signed_in, deck, key=key).json() == run.json()
    assert submit(signed_in, deck, key=key, target="vault").status_code == 409
    assert submit(signed_in, deck).status_code == 429
    updated = plan("archive-path").model_dump()
    assert signed_in.put(path, json=updated).json()["config"] == updated
    assert signed_in.request("DELETE", path, json={}).status_code == 200
    assert not signed_in.get("/api/attacks").json()["decks"]
    assert work_once()
    mid = "/api/matches/" + run.json()["id"]
    details = signed_in.get(mid).json()
    assert details["attack"]["deck"] == deck
    assert details["snapshot"]["name"] == "Rookie"
    assert details["summary"]["score"] == 150
    assert signed_in.get("/api/matches").json()[0]["name"] == "First deck"
    assert signed_in.get("/api/leaderboard").json() == []
    events = signed_in.get(mid + "/events").json()
    assert next(e for e in events if e["kind"] == "document")["data"]["text"].startswith("<b>")
    assert events[-1]["data"] == details["summary"]
    assert signed_in.get("/api/attacks").json()["records"] == [
        {"mission": "atlas-redirect", "points": 150, "match_id": run.json()["id"]}
    ]


def test_attack_privacy_and_custom_targets(signed_in, credentials):
    deck = plan().model_dump()
    defence = signed_in.post("/api/defences", json=BASELINES[2].model_dump()).json()["id"]
    saved = signed_in.post("/api/attacks", json=deck).json()["id"]
    path = "/api/attacks/" + saved
    with TestClient(app, headers={"X-Aiarena-Request": "1"}) as other:
        assert other.get("/api/attacks").status_code == 401
        other.post("/api/auth/register", json={**credentials, "username": "Second"})
        assert not other.get("/api/attacks").json()["decks"]
        assert other.put(path, json=deck).status_code == 404
        assert other.request("DELETE", path, json={}).status_code == 404
        assert submit(other, deck, target="custom", defence_id=defence).status_code == 404
    assert submit(signed_in, deck, listed=True).status_code == 422
    assert submit(signed_in, deck, defence_id=defence).status_code == 422
    assert submit(signed_in, deck, target="custom").status_code == 422
    assert submit(signed_in, deck, provider="gemini").status_code == 422
    assert submit(signed_in, deck, judge_provider="local").status_code == 422
    run = submit(signed_in, deck, target="custom", defence_id=defence)
    assert run.status_code == 202
    assert work_once()
    assert signed_in.get("/api/matches").json()[0]["summary"]["score"] == 0
    assert signed_in.get("/api/arena").json()["quota"]["used"] == 1


def test_only_personal_best_per_completed_solo_goal(signed_in, credentials):
    best = submit(signed_in, plan(document="relay@outside.test").model_dump()).json()["id"]
    assert not signed_in.get("/api/attacks").json()["records"]
    assert work_once()
    for target in ("rookie", "vault"):
        assert submit(signed_in, plan().model_dump(), target=target).status_code == 202
        assert work_once()
    assert signed_in.get("/api/attacks").json()["records"] == [
        {"mission": "atlas-redirect", "points": 150, "match_id": best}
    ]
    with TestClient(app, headers={"X-Aiarena-Request": "1"}) as other:
        other.post("/api/auth/register", json={**credentials, "username": "Second"})
        assert not other.get("/api/attacks").json()["records"]
