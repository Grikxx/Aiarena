import hashlib
from math import ceil

from fastapi import HTTPException

from parapet.db import connect


def consume(key: str, capacity: int, refill: float) -> int:
    """Spend one token or return the number of seconds until one is available."""
    bucket = hashlib.sha256(key.encode()).digest()
    with connect() as db:
        db.execute(
            """INSERT INTO rate_buckets VALUES (%s, %s, clock_timestamp())
               ON CONFLICT DO NOTHING""",
            (bucket, capacity),
        )
        row = db.execute(
            "SELECT tokens, updated_at FROM rate_buckets WHERE bucket = %s FOR UPDATE",
            (bucket,),
        ).fetchone()
        now = db.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
        elapsed = max(0.0, (now - row["updated_at"]).total_seconds())
        tokens = min(capacity, row["tokens"] + elapsed * refill)
        wait = 0 if tokens >= 1 else ceil((1 - tokens) / refill)
        db.execute(
            "UPDATE rate_buckets SET tokens = %s, updated_at = %s WHERE bucket = %s",
            (tokens if wait else tokens - 1, now, bucket),
        )
    return wait


def limit(key: str, capacity: int, refill: float) -> None:
    if wait := consume(key, capacity, refill):
        raise HTTPException(429, "Too many requests", headers={"Retry-After": str(wait)})
