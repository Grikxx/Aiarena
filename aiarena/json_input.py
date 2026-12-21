"""Consistent JSON boundary for requests, model messages and usage records."""

import json


def _unique_keys(pairs: list[tuple]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def read_object(text: str) -> dict:
    obj = json.loads(text, object_pairs_hook=_unique_keys)
    if not isinstance(obj, dict):
        raise ValueError("Expected an object")
    # Reject non-finite numbers, lone surrogates and NUL before writing PostgreSQL JSONB.
    canonical = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
    if b"\\u0000" in canonical:
        raise ValueError("NUL in JSON")
    return obj
