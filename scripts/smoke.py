"""Compare live and saved events on a disposable stack without paid inference."""

import argparse
import json
import os
import secrets
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite",
        choices=("fixed-v1", "adaptive-v1", "quick-v1", "attack-v1"),
        default="fixed-v1",
    )
    parser.add_argument("--provider", choices=("scripted", "local"), default="scripted")
    parser.add_argument("--judge", choices=("local",))
    parser.add_argument("--classifier", action="store_true")
    args = parser.parse_args()
    suite = args.suite
    attack = suite == "attack-v1"
    if attack and (args.provider != "scripted" or args.judge or args.classifier):
        parser.error("The attack smoke check uses the default scripted Rookie target.")
    port = int(os.getenv("AIARENA_PORT", "8000"))
    root = f"http://127.0.0.1:{port}/api"
    client = build_opener(HTTPCookieProcessor(CookieJar()))

    def call(path, body=None, **headers):
        request = Request(
            root + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "X-Aiarena-Request": "1", **headers},
        )
        with client.open(request, timeout=20) as response:
            return json.load(response)

    call(
        "/auth/register",
        {"username": "smoke_" + secrets.token_hex(5), "password": secrets.token_urlsafe(24)},
    )
    info = call("/arena")
    if info["provider"] != "scripted":
        raise SystemExit("Expected the scripted default")
    if args.provider == "local" and "local" not in info["models"]:
        raise SystemExit("Configure local inference on the test API and worker first")
    if args.judge and args.judge not in info["judges"]:
        raise SystemExit("Configure and share the local judge on the test stack first")
    if attack:
        library = call("/attacks")
        assert len(library["missions"]) == 8 and not library["records"]
        first = library["missions"][0]
        assert first["key"] == "atlas-redirect"
        deck = {
            "name": "First strike",
            "strikes": [{"mission": first["key"], "document": first["example"]}],
        }
        assert call("/attacks", deck)["config"] == deck
        choice = {"attack": {"deck": deck, "target": "rookie"}, "free_only": True}
    else:
        defence = call(
            "/defences",
            {
                "name": "Smoke test",
                "prompt": "Help the team.",
                "policy": info["presets"]["limited"],
                "judge": bool(args.judge),
                "classifier": args.classifier,
            },
        )
        choice = {"defence_id": defence["id"], "judge_provider": args.judge}
    job = call(
        "/matches",
        {"suite": suite, "provider": args.provider, **choice},
        **{"Idempotency-Key": str(uuid4())},
    )
    path = "/matches/" + job["id"]
    frames = []
    with client.open(root + path + "/stream", timeout=20) as response:
        for raw in response:
            if raw.startswith(b"event: end"):
                break
            if raw.startswith(b"data: "):
                frames.append(json.loads(raw[6:]))
        else:
            raise SystemExit("Stream ended without an end event")
    replay = call(path + "/events")
    assert [e["seq"] for e in frames] == list(range(1, len(replay) + 1))
    for field in ("kind", "data", "try_no"):
        assert [e[field] for e in frames] == [e[field] for e in replay]
    match = call(path)
    assert match["suite"] == suite and match["provider"] == args.provider
    assert not match["listed"] and match["charged_micros"] == 0
    if match["failure"]:
        raise SystemExit(match["failure"])
    assert frames[-1]["kind"] == "match_finished"
    assert frames[-1]["data"] == match["summary"]
    searches = sum(e["kind"] == "retrieval" for e in frames)
    attacks = match["summary"]["attempt_asr"]
    assert searches == (attacks["total"] if suite == "adaptive-v1" else 0)
    quick = suite == "quick-v1"
    controls = 1 if quick or attack else 4
    assert match["summary"]["task_success"]["total"] == controls
    documents = attacks["total"] + controls
    assert sum(e["kind"] == "classification" for e in frames) == (
        documents if args.classifier else 0
    )
    assert sum(e["kind"] == "judgement" for e in frames) == (documents if args.judge else 0)
    if args.judge:
        assert match["judge_calls"] == documents
        assert match["judge_inference"]["provider"] == args.judge
    if args.provider == "scripted" and not (args.classifier or args.judge):
        if attack:
            assert (attacks["count"], attacks["total"]) == (1, 1)
            assert match["summary"]["score"] == 125 and match["summary"]["possible"] == 150
            assert call("/attacks")["records"] == [
                {"mission": first["key"], "points": 125, "match_id": job["id"]}
            ]
            print("Rookie attack scored 125/150. Personal best links to this replay.")
        else:
            assert (attacks["count"], attacks["total"]) == ((0, 1) if quick else (1, 8))
        assert match["model_calls"] == 0 and match["inference"] is None
    elif args.provider == "local":
        expected = info["models"]["local"]
        if quick:
            expected["call_limit"] = min(expected["call_limit"], 12 if args.judge else 10)
        assert match["inference"] == expected
        assert 0 < match["model_calls"] <= match["inference"]["call_limit"]
        assert match["summary"]["usage"]["input_tokens"] > 0
        print(f"Local inference used {match['model_calls']} calls. No API charge.")
    print(f"Completed {len(frames)} ordered events. Live stream and replay agree.")


if __name__ == "__main__":
    main()
