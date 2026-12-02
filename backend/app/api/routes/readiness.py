"""Readiness endpoint: proves the process can reach its database."""

from __future__ import annotations

import logging
from typing import Final

from fastapi import APIRouter, Request, Response

from app.api.middleware import CACHE_CONTROL_HEADER, NO_STORE_VALUE
from app.core.errors import AppError
from app.db.client import Database
from app.schemas.readiness import ReadinessChecks, ReadinessResponse

logger = logging.getLogger("app.database")

router = APIRouter(tags=["health"])

NOT_READY_CODE: Final = "not_ready"
NOT_READY_MESSAGE: Final = "The service is not ready."

_NOT_READY_RESPONSE: Final[dict[str, object]] = {
    "description": (
        "The service is not ready. details.checks.database is "
        "'not_configured' when DATABASE_URL is absent or 'unavailable' when the "
        "probe failed or timed out."
    ),
    "content": {
        "application/json": {
            "example": {
                "error": {
                    "code": NOT_READY_CODE,
                    "message": NOT_READY_MESSAGE,
                    "details": {"checks": {"database": "unavailable"}},
                    "request_id": "0f8fad5b-d9cb-469f-a165-70867728950e",
                }
            }
        }
    },
}


def _not_ready(database_state: str) -> AppError:
    """Build the readiness failure without naming a host, DSN, or driver error."""
    return AppError(
        NOT_READY_CODE,
        NOT_READY_MESSAGE,
        status_code=503,
        details={"checks": {"database": database_state}},
        headers={CACHE_CONTROL_HEADER: NO_STORE_VALUE},
    )


async def _probe(database: Database) -> bool:
    """Run the probe; an unexpected error must fail closed, never 500."""
    try:
        return await database.ping()
    except Exception as exc:
        logger.warning(
            "readiness_probe_error",
            extra={"event": "readiness_probe_error", "error_type": type(exc).__name__},
        )
        return False


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    responses={503: _NOT_READY_RESPONSE},
)
async def read_readiness(request: Request, response: Response) -> ReadinessResponse:
    """Report database readiness; it does not call Gemini or Storage."""
    database = getattr(request.app.state, "database", None)
    if not isinstance(database, Database) or not database.is_configured:
        raise _not_ready("not_configured")
    if not await _probe(database):
        raise _not_ready("unavailable")
    response.headers[CACHE_CONTROL_HEADER] = NO_STORE_VALUE
    return ReadinessResponse(status="ready", checks=ReadinessChecks(database="ok"))
