"""Readiness response schema."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ReadinessChecks(BaseModel):
    """Dependency checks that passed; clients must treat this as an open object."""

    model_config = ConfigDict(extra="forbid")

    database: Literal["ok"]


class ReadinessResponse(BaseModel):
    """Ready payload: dependency state only, never connection details."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ready"]
    checks: ReadinessChecks
