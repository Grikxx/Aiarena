import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from aiarena.config import settings
from aiarena.json_input import read_object

MAX_BODY = 32_768
logger = logging.getLogger("aiarena")


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error(422, "Invalid request. Check the fields and policy.")


async def validate_write(request: Request) -> JSONResponse | None:
    headers = request.headers
    if headers.getlist("x-aiarena-request") != ["1"]:
        return error(403, "Missing or ambiguous request header")
    if headers.getlist("sec-fetch-site") not in ([], ["same-origin"], ["none"]):
        return error(403, "Cross-origin request refused")
    hosts = headers.getlist("host")
    origins = headers.getlist("origin")
    scheme = "https" if settings().secure_cookies else request.scope["scheme"]
    if len(hosts) != 1 or not hosts[0] or (origins and origins != [f"{scheme}://{hosts[0]}"]):
        return error(403, "Cross-origin request refused")
    singles = ("content-type", "content-length", "idempotency-key")
    if any(len(headers.getlist(name)) > 1 for name in singles):
        return error(400, "Ambiguous request headers")
    if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return error(415, "Send a JSON object")
    size = headers.get("content-length", "")
    if not size.isdecimal() or len(size) > 6 or int(size) > MAX_BODY:
        return error(413, "Request too large or length missing")
    try:
        raw = await request.body()
        read_object(raw.decode())
        if len(raw) != int(size):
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
