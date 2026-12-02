"""Transaction-local propagation of the authenticated identity to PostgreSQL.

RLS policies call ``auth.uid()``, which reads the ``request.jwt.*`` settings. The
settings are set with ``is_local = true`` so a pooled connection cannot carry one
request's identity into the next. Both the legacy and JSON keys are set: the
deployed ``auth.uid()`` checks the legacy key first, so leaving it stale would be
worse than redundant.
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.context import AuthContext

SET_REQUEST_CLAIMS: Final = text(
    "select set_config('request.jwt.claims', :claims, true), "
    "set_config('request.jwt.claim.sub', :subject, true)"
)


def claims_document(auth: AuthContext, *, issuer: str | None = None) -> str:
    """Return the compact JSON claims document used by ``auth.uid()``."""
    claims: dict[str, object] = {
        "sub": str(auth.user_id),
        "role": auth.role,
        "exp": int(auth.exp.astimezone(UTC).timestamp()),
    }
    if issuer:
        claims["iss"] = issuer
    return json.dumps(claims, separators=(",", ":"), ensure_ascii=True)


async def set_request_claims(
    connection: AsyncConnection,
    auth: AuthContext,
    *,
    issuer: str | None = None,
) -> None:
    """Set the verified identity for the current transaction only."""
    await connection.execute(
        SET_REQUEST_CLAIMS,
        {"claims": claims_document(auth, issuer=issuer), "subject": str(auth.user_id)},
    )
