"""Ownership checks must not leak the existence of another user's resource."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.auth.authorization import (
    CONVERSATION_NOT_FOUND_CODE,
    CONVERSATION_NOT_FOUND_MESSAGE,
    DOCUMENT_NOT_FOUND_CODE,
    DOCUMENT_NOT_FOUND_MESSAGE,
    ensure_owner,
)
from app.auth.context import AuthContext
from app.core.errors import AppError


def _context() -> AuthContext:
    return AuthContext(
        user_id=uuid4(),
        role="authenticated",
        exp=datetime(2030, 1, 1, tzinfo=UTC),
    )


def test_owner_can_access_their_own_resource() -> None:
    context = _context()

    ensure_owner(context.user_id, context)


def test_cross_user_access_uses_the_document_not_found_contract() -> None:
    context = _context()

    with pytest.raises(AppError) as excinfo:
        ensure_owner(uuid4(), context)

    error = excinfo.value
    assert error.status_code == 404
    assert error.code == DOCUMENT_NOT_FOUND_CODE
    assert error.message == DOCUMENT_NOT_FOUND_MESSAGE
    assert error.details is None
    assert error.headers == {"Cache-Control": "no-store"}


def test_cross_user_access_uses_the_conversation_not_found_contract() -> None:
    context = _context()

    with pytest.raises(AppError) as excinfo:
        ensure_owner(
            uuid4(),
            context,
            code=CONVERSATION_NOT_FOUND_CODE,
            message=CONVERSATION_NOT_FOUND_MESSAGE,
        )

    assert excinfo.value.code == CONVERSATION_NOT_FOUND_CODE
    assert excinfo.value.message == CONVERSATION_NOT_FOUND_MESSAGE
