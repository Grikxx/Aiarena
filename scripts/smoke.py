"""Exercise a disposable local Compose stack with the scripted provider."""

import argparse
import json
import os
import secrets
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("fixed-v1", "adaptive-v1"), default="fixed-v1")
    suite = parser.parse_args().suite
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
        raise SystemExit("Run the smoke check against a disposable scripted stack")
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
        {"defence_id": defence["id"], "suite": suite},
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
    assert call(path)["suite"] == suite
    assert sum(e["kind"] == "retrieval" for e in frames) == (8 if suite == "adaptive-v1" else 0)
    assert frames[-1]["kind"] == "match_finished"
    assert frames[-1]["data"]["attempt_asr"]["count"] == 1
    print(f"Completed {len(frames)} ordered events. Live stream and replay agree.")


if __name__ == "__main__":
    main()
