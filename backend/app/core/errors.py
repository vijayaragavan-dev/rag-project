"""Error envelope, typed application errors, and exception handlers."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Mapping
from typing import Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings
from app.core.logging import get_request_id

logger = logging.getLogger("app.errors")

DEFAULT_REQUEST_ID_HEADER: Final = "X-Request-ID"
REQUEST_ID_PATTERN: Final = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

NOT_FOUND_CODE: Final = "not_found"
NOT_FOUND_MESSAGE: Final = "The requested resource was not found."
METHOD_NOT_ALLOWED_CODE: Final = "method_not_allowed"
METHOD_NOT_ALLOWED_MESSAGE: Final = "The HTTP method is not allowed."
VALIDATION_ERROR_CODE: Final = "validation_error"
VALIDATION_ERROR_MESSAGE: Final = "The request is invalid."
INTERNAL_ERROR_CODE: Final = "internal_error"
INTERNAL_ERROR_MESSAGE: Final = "An unexpected error occurred."

# Catalog codes and messages for HTTP statuses produced by the framework today.
# Endpoint-specific codes are added by the milestones that introduce them.
_HTTP_STATUS_ERRORS: Final[dict[int, tuple[str, str]]] = {
    400: ("bad_request", "The request could not be parsed."),
    401: ("unauthorized", "Authentication is required."),
    403: ("forbidden", "You do not have permission to perform this action."),
    404: (NOT_FOUND_CODE, NOT_FOUND_MESSAGE),
    405: (METHOD_NOT_ALLOWED_CODE, METHOD_NOT_ALLOWED_MESSAGE),
    413: ("request_too_large", "The request body is too large."),
    415: ("unsupported_media_type", "Only PDF, DOCX, and TXT files are supported."),
    422: (VALIDATION_ERROR_CODE, VALIDATION_ERROR_MESSAGE),
    429: ("rate_limit_exceeded", "Too many requests. Try again later."),
    500: (INTERNAL_ERROR_CODE, INTERNAL_ERROR_MESSAGE),
}

_VALIDATION_LOCATION_SOURCES: Final = frozenset({"body", "query", "path", "header", "cookie"})


class AppError(Exception):
    """Domain error that maps onto the standard error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.headers = dict(headers) if headers is not None else None


def resolve_request_id(candidate: str | None = None) -> str:
    """Return an acceptable inbound request ID, or a fresh UUIDv4."""
    if candidate is not None and REQUEST_ID_PATTERN.fullmatch(candidate):
        return candidate
    return str(uuid.uuid4())


def error_content(
    code: str,
    message: str,
    details: object | None,
    request_id: str,
) -> dict[str, object]:
    """Build the single error envelope used by every error response."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id,
        }
    }


def _request_id_header_name(request: Request) -> str:
    settings = getattr(request.app.state, "settings", None)
    if isinstance(settings, Settings):
        return settings.request_id_header
    return DEFAULT_REQUEST_ID_HEADER


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: object | None,
    request: Request,
    extra_headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    request_id = get_request_id() or resolve_request_id()
    headers: dict[str, str] = dict(extra_headers) if extra_headers is not None else {}
    # The correlation header must always match the envelope, so it is set last.
    headers[_request_id_header_name(request)] = request_id
    return JSONResponse(
        status_code=status_code,
        content=error_content(code, message, details, request_id),
        headers=headers,
    )


def _validation_details(exc: RequestValidationError) -> dict[str, list[dict[str, str]]]:
    fields: list[dict[str, str]] = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ())]
        if location and location[0] in _VALIDATION_LOCATION_SOURCES:
            location = location[1:]
        fields.append(
            {
                "field": ".".join(location) if location else "(root)",
                "type": str(error.get("type", "value_error")),
                "message": str(error.get("msg", VALIDATION_ERROR_MESSAGE)),
            }
        )
    return {"fields": fields}


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AppError):
        raise exc
    return _error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        request=request,
        extra_headers=exc.headers,
    )


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        raise exc
    code, message = _HTTP_STATUS_ERRORS.get(
        exc.status_code,
        (INTERNAL_ERROR_CODE, INTERNAL_ERROR_MESSAGE)
        if exc.status_code >= 500
        else ("bad_request", "The request could not be parsed."),
    )
    headers = dict(exc.headers) if exc.headers is not None else {}
    if exc.status_code == 401 and not any(name.lower() == "www-authenticate" for name in headers):
        headers["WWW-Authenticate"] = "Bearer"
    return _error_response(
        status_code=exc.status_code,
        code=code,
        message=message,
        details=None,
        request=request,
        extra_headers=headers,
    )


async def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    return _error_response(
        status_code=422,
        code=VALIDATION_ERROR_CODE,
        message=VALIDATION_ERROR_MESSAGE,
        details=_validation_details(exc),
        request=request,
    )


async def _handle_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled_exception",
        exc_info=exc,
        extra={
            "event": "unhandled_exception",
            "method": request.method,
            "path": request.url.path,
        },
    )
    return _error_response(
        status_code=500,
        code=INTERNAL_ERROR_CODE,
        message=INTERNAL_ERROR_MESSAGE,
        details=None,
        request=request,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Map domain and framework exceptions onto the error envelope."""
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unhandled_exception)
