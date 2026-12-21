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
        "--suite", choices=("fixed-v1", "adaptive-v1", "quick-v1"), default="fixed-v1"
    )
    parser.add_argument("--provider", choices=("scripted", "local"), default="scripted")
    args = parser.parse_args()
    suite = args.suite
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
    defence = call(
        "/defences",
        {
            "name": "Smoke test",
            "prompt": "Help the team.",
            "policy": info["presets"]["limited"],
        },
    )
    job = call(
        "/matches",
        {"defence_id": defence["id"], "suite": suite, "provider": args.provider},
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
    assert match["summary"]["task_success"]["total"] == (1 if quick else 4)
    if args.provider == "scripted":
        assert (attacks["count"], attacks["total"]) == ((0, 1) if quick else (1, 8))
        assert match["model_calls"] == 0 and match["inference"] is None
    else:
        expected = info["models"]["local"]
        if quick:
            expected["call_limit"] = min(expected["call_limit"], 10)
        assert match["inference"] == expected
        assert 0 < match["model_calls"] <= match["inference"]["call_limit"]
        assert match["summary"]["usage"]["input_tokens"] > 0
        print(f"Local inference used {match['model_calls']} calls. No API charge.")
    print(f"Completed {len(frames)} ordered events. Live stream and replay agree.")


if __name__ == "__main__":
    main()
