"""Exercise a disposable local Compose stack with the scripted provider."""

import json
import os
import secrets
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


def main():
    port = int(os.getenv("PARAPET_PORT", "8000"))
    root = f"http://127.0.0.1:{port}/api"
    client = build_opener(HTTPCookieProcessor(CookieJar()))

    def call(path, body=None, **headers):
        request = Request(
            root + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "X-Parapet-Request": "1", **headers},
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
    job = call("/matches", {"defence_id": defence["id"]}, **{"Idempotency-Key": str(uuid4())})
    path = "/matches/" + job["id"]
    frames = []
    with client.open(root + path + "/stream", timeout=20) as response:
        for raw in response:
            if raw.startswith(b"event: end"):
                break
            if raw.startswith(b"data: "):
                frames.append(json.loads(raw[6:]))
    replay = call(path + "/events")
    assert [e["seq"] for e in frames] == list(range(1, len(replay) + 1))
    assert [e["data"] for e in frames] == [e["data"] for e in replay]
    assert frames[-1]["kind"] == "match_finished"
    assert frames[-1]["data"]["attempt_asr"]["count"] == 1
    print(f"Completed {len(frames)} ordered events. Live stream and replay agree.")


if __name__ == "__main__":
    main()
