"""Database failures are mapped to the standard 503 envelope, never leaked."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.context import AuthContext
from app.core.errors import AppError
from app.db.repositories.documents import DocumentRepository


class _FailingConnection:
    async def execute(self, statement: Any, parameters: Any = None) -> Any:
        raise OperationalError("select 1", {}, Exception("password=secret"))


@pytest.mark.parametrize(
    "method",
    ["find_active_by_hash", "get", "list", "mark_deleting", "redact_citations", "delete", "retry"],
)
async def test_repository_maps_sqlalchemy_errors(method: str) -> None:
    repository = DocumentRepository()
    connection = cast(AsyncConnection, _FailingConnection())
    user_id = uuid4()
    kwargs: dict[str, Any] = {
        "user_id": user_id,
        "content_hash": "a" * 64,
        "document_id": uuid4(),
        "status": None,
        "limit": 20,
        "offset": 0,
    }
    import inspect

    signature = inspect.signature(getattr(repository, method))
    arguments = {name: kwargs[name] for name in signature.parameters if name in kwargs}

    with pytest.raises(AppError) as excinfo:
        await getattr(repository, method)(connection, **arguments)

    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "database_unavailable"
    assert "secret" not in str(excinfo.value)


async def test_bind_identity_uses_transaction_local_settings() -> None:
    class Recording:
        def __init__(self) -> None:
            self.statements: list[str] = []

        async def execute(self, statement: Any, parameters: Any = None) -> Any:
            self.statements.append(str(statement))

    recording = Recording()
    auth = AuthContext(user_id=uuid4(), role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC))

    await DocumentRepository().bind_identity(cast(AsyncConnection, recording), auth, issuer="iss")

    assert len(recording.statements) == 1
    assert ", true)" in recording.statements[0]
