"""Reusable ownership checks for user-scoped resources.

Cross-user access is deliberately indistinguishable from a missing resource: a
403 would confirm that the resource exists and belongs to someone else.
"""

from __future__ import annotations

from uuid import UUID

from app.auth.context import AuthContext
from app.core.errors import AppError

DOCUMENT_NOT_FOUND_CODE = "document_not_found"
DOCUMENT_NOT_FOUND_MESSAGE = "The requested document does not exist."
CONVERSATION_NOT_FOUND_CODE = "conversation_not_found"
CONVERSATION_NOT_FOUND_MESSAGE = "The requested conversation does not exist."


def ensure_owner(
    owner_id: UUID,
    auth: AuthContext,
    *,
    code: str = DOCUMENT_NOT_FOUND_CODE,
    message: str = DOCUMENT_NOT_FOUND_MESSAGE,
) -> None:
    """Raise the resource's 404 unless the verified identity owns the row."""
    if owner_id != auth.user_id:
        raise AppError(code, message, status_code=404, headers={"Cache-Control": "no-store"})
