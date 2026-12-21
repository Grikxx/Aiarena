import json
import logging
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from aiarena.config import settings

MAX_BODY = 32_768
logger = logging.getLogger("aiarena")


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error(422, "Invalid request. Check the fields and policy.")


def unique_keys(pairs: list[tuple]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


async def validate_write(request: Request) -> JSONResponse | None:
    headers = request.headers
    if headers.get("x-aiarena-request") != "1":
        return error(403, "Missing request header")
    if headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
        return error(403, "Cross-origin request refused")
    if value := headers.get("origin"):
        origin = urlsplit(value)
        scheme = "https" if settings().secure_cookies else request.url.scheme
        if origin.netloc != headers.get("host") or origin.scheme != scheme:
            return error(403, "Cross-origin request refused")
    if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return error(415, "Send a JSON object")
    size = headers.get("content-length", "")
    if not size.isdecimal() or len(size) > 6 or int(size) > MAX_BODY:
        return error(413, "Request too large or length missing")
    try:
        raw = await request.body()
        payload = json.loads(raw.decode(), object_pairs_hook=unique_keys)
        if not isinstance(payload, dict) or len(raw) != int(size):
            raise ValueError
        canonical = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        if b"\\u0000" in canonical:
            raise ValueError
    except ValueError, RecursionError:
        return error(400, "Invalid JSON object")
    return None


async def protect(request: Request, call_next):
    try:
        denied = None
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            denied = await validate_write(request)
        response = denied or await call_next(request)
    except Exception as exc:
        # Exception messages and tracebacks can include user data or upstream credentials.
        logger.error("Request failed (%s)", type(exc).__name__)
        response = error(500, "Request failed")
    response.headers.update(
        {
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        }
    )
    return response
