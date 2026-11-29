"""API key check for the calendar service.

Every request must send the key in the X-API-Key header, except /health (used by the container healthcheck)
and CORS preflight requests. The expected key comes from the CALENDAR_API_KEY environment variable of that
instance (set in its .env, so dev and prod each have their own key).

Deny by default: if CALENDAR_API_KEY is not set, every protected request is refused. The key goes in a
header, never in the URL, because query strings end up in logs.
"""

import hmac
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

API_KEY_HEADER = "X-API-Key"
API_KEY_ENV = "CALENDAR_API_KEY"
PUBLIC_PATHS = frozenset({"/health"})


def key_is_valid(supplied: str | None, expected: str | None) -> bool:
    """True only when both keys are set and match. Compared in constant time."""
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def install_api_key_check(app: FastAPI) -> None:
    @app.middleware("http")
    async def require_api_key(request: Request, call_next):
        if request.method == "OPTIONS" or request.url.path in PUBLIC_PATHS:
            return await call_next(request)
        if not key_is_valid(request.headers.get(API_KEY_HEADER), os.environ.get(API_KEY_ENV, "")):
            return JSONResponse({"status": "error", "message": "missing or invalid API key"}, status_code=401)
        return await call_next(request)
