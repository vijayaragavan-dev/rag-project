"""Liveness response schema."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    """Minimal liveness payload; it exposes no version, environment, or dependency state."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
