"""Per-container readiness marker. Only a successful queue poll or lease renewal counts."""

import os
import time
from pathlib import Path

MARKER = Path("/tmp/aiarena-worker-ready")
MAX_AGE = 120


def report() -> None:
    if os.getenv("AIARENA_WORKER_HEALTH") == "1":
        MARKER.touch(mode=0o600)


def healthy() -> bool:
    try:
        age = time.time() - MARKER.stat().st_mtime
    except OSError:
        return False
    return 0 <= age <= MAX_AGE


if __name__ == "__main__":
    raise SystemExit(0 if healthy() else 1)
