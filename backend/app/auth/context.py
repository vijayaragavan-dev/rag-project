"""Authenticated identity derived only from a verified Supabase token."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AuthContext:
    """The minimum verified identity a route or repository may rely on.

    The raw JWT, email address, and full claim set are deliberately absent: a
    consumer cannot accidentally log or forward them.
    """

    user_id: UUID
    role: str
    exp: datetime
    jti: str | None = None
