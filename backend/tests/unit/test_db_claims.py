"""Transaction-local identity propagation tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.context import AuthContext
from app.db.claims import claims_document, set_request_claims


class _RecordingConnection:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, statement: Any, parameters: dict[str, Any]) -> None:
        self.calls.append((str(statement), parameters))


def _context() -> AuthContext:
    return AuthContext(
        user_id=uuid4(),
        role="authenticated",
        exp=datetime(2030, 1, 1, tzinfo=UTC),
        jti="test-jti",
    )


def test_claims_document_contains_only_the_verified_identity() -> None:
    context = _context()

    document = json.loads(claims_document(context))

    assert document == {
        "sub": str(context.user_id),
        "role": "authenticated",
        "exp": 1893456000,
    }
    assert "jti" not in document
    assert "token" not in document


def test_claims_document_can_include_a_validated_issuer() -> None:
    document = json.loads(claims_document(_context(), issuer="https://project.supabase.co/auth/v1"))

    assert document["iss"] == "https://project.supabase.co/auth/v1"


async def test_set_request_claims_sets_both_keys_for_the_transaction_only() -> None:
    connection = _RecordingConnection()
    context = _context()

    await set_request_claims(cast(AsyncConnection, connection), context)

    assert len(connection.calls) == 1
    statement, parameters = connection.calls[0]
    assert statement.count("set_config(") == 2
    assert statement.count(", true)") == 2
    assert "request.jwt.claims" in statement
    assert "request.jwt.claim.sub" in statement
    assert parameters["subject"] == str(context.user_id)
    assert json.loads(parameters["claims"])["sub"] == str(context.user_id)
