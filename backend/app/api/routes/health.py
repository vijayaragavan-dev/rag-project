"""Liveness endpoint."""

from fastapi import APIRouter

from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def read_health() -> HealthResponse:
    """Report that the process is accepting requests; no dependencies are checked."""
    return HealthResponse(status="ok")
