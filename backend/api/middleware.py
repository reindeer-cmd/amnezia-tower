"""HTTP middleware: request logging and optional HTTP Basic auth."""
from __future__ import annotations

import base64
import hmac
import logging
import time
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from ..infrastructure.config import Settings


class BasicAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next):
        if not self.settings.dashboard_password or request.url.path == "/healthz":
            return await call_next(request)
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("basic "):
            return self._unauthorized()
        try:
            decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
        except Exception:  # noqa: BLE001
            return self._unauthorized()
        expected = f"{self.settings.dashboard_user}:{self.settings.dashboard_password}"
        if not hmac.compare_digest(decoded, expected):
            return self._unauthorized()
        return await call_next(request)

    @staticmethod
    def _unauthorized() -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={"error": "authentication required"},
            headers={"WWW-Authenticate": 'Basic realm="Amnezia Tower"'},
        )


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.logger = logging.getLogger("amnezia.api")

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            self.logger.exception(
                "request failed method=%s path=%s request_id=%s",
                request.method,
                request.url.path,
                request_id,
            )
            raise
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        client = getattr(request.client, "host", "-") if request.client else "-"
        log = self.logger.debug if request.url.path.startswith("/static/") else self.logger.info
        log(
            "%s %s -> %s %.1fms client=%s request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            client,
            request_id,
        )
        return response


__all__ = ["BasicAuthMiddleware", "RequestLoggingMiddleware"]
