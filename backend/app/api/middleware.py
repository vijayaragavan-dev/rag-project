"""Pure ASGI middleware for request correlation and response hardening."""

from __future__ import annotations

import logging
from typing import Final

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import AppEnv, Settings
from app.core.errors import (
    INTERNAL_ERROR_CODE,
    INTERNAL_ERROR_MESSAGE,
    error_content,
    resolve_request_id,
)
from app.core.logging import reset_request_id, set_request_id

logger = logging.getLogger("app.middleware")

SECURITY_HEADER_ITEMS: Final[tuple[tuple[str, str], ...]] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
)

CONTENT_SECURITY_POLICY_HEADER: Final = "Content-Security-Policy"
CONTENT_SECURITY_POLICY_API: Final = (
    "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)

CACHE_CONTROL_HEADER: Final = "Cache-Control"
NO_STORE_VALUE: Final = "no-store"
HSTS_HEADER: Final = "Strict-Transport-Security"


def is_api_path(path: str, api_prefix: str) -> bool:
    """Return whether a request path belongs to the versioned API."""
    return path == api_prefix or path.startswith(f"{api_prefix}/")


def apply_security_headers(
    headers: MutableHeaders,
    *,
    settings: Settings,
    path: str,
    content_type: str | None,
) -> None:
    """Apply response hardening; the strict CSP is limited to JSON API payloads.

    Applying ``default-src 'none'`` to HTML would block Swagger UI and ReDoc assets,
    so the CSP is keyed off the outgoing content type instead of the route.
    """
    if not settings.security_headers_enabled:
        return
    for name, value in SECURITY_HEADER_ITEMS:
        headers[name] = value
    if content_type is not None and "application/json" in content_type.lower():
        headers[CONTENT_SECURITY_POLICY_HEADER] = CONTENT_SECURITY_POLICY_API
    if is_api_path(path, settings.api_v1_prefix):
        headers[CACHE_CONTROL_HEADER] = NO_STORE_VALUE
    if settings.app_env is AppEnv.PRODUCTION and settings.hsts_enabled:
        headers[HSTS_HEADER] = f"max-age={settings.hsts_max_age_seconds}"


class RequestIdMiddleware:
    """Correlate every request and guarantee an envelope on unhandled failures."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = resolve_request_id(Headers(scope=scope).get(self.settings.request_id_header))
        path = str(scope.get("path", ""))
        token = set_request_id(request_id)
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                MutableHeaders(scope=message)[self.settings.request_id_header] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            logger.exception(
                "unhandled_exception",
                extra={
                    "event": "unhandled_exception",
                    "method": scope.get("method"),
                    "path": path,
                },
            )
            if response_started:
                # The response is already on the wire; the server must abort it.
                raise
            response = JSONResponse(
                status_code=500,
                content=error_content(
                    INTERNAL_ERROR_CODE, INTERNAL_ERROR_MESSAGE, None, request_id
                ),
            )
            # This response never reaches the inner security-header middleware.
            apply_security_headers(
                response.headers,
                settings=self.settings,
                path=path,
                content_type=response.headers.get("content-type"),
            )
            await response(scope, receive, send_with_request_id)
        finally:
            reset_request_id(token)


class SecurityHeadersMiddleware:
    """Add hardening headers to every HTTP response."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                apply_security_headers(
                    response_headers,
                    settings=self.settings,
                    path=path,
                    content_type=response_headers.get("content-type"),
                )
            await send(message)

        await self.app(scope, receive, send_with_security_headers)
