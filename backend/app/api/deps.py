"""Shared FastAPI dependencies."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError
from app.db.client import Database, DatabaseNotConfiguredError, sanitize_database_error

logger = logging.getLogger("app.database")

DATABASE_UNAVAILABLE_CODE = "database_unavailable"
# Catalog string from api-contracts.md §8; keep the user-visible text identical.
DATABASE_UNAVAILABLE_MESSAGE = "The service is temporarily unavailable."


def get_database(request: Request) -> Database:
    """Return the process database client, or fail with the standard envelope."""
    database = getattr(request.app.state, "database", None)
    if not isinstance(database, Database) or not database.is_configured:
        raise AppError(
            DATABASE_UNAVAILABLE_CODE,
            DATABASE_UNAVAILABLE_MESSAGE,
            status_code=503,
        )
    return database


@asynccontextmanager
async def _request_transaction(database: Database) -> AsyncIterator[AsyncConnection]:
    """Map connection and statement failures to the 503 contract, sanitized.

    The handler never sees driver text: an uncaught ``OperationalError`` would
    otherwise become a 500 whose logged traceback quotes the exchange.
    """
    try:
        async with database.transaction() as connection:
            yield connection
    except (DatabaseNotConfiguredError, SQLAlchemyError) as exc:
        logger.warning(
            "database_request_failed",
            extra={
                "event": "database_request_failed",
                "error_type": type(exc).__name__,
                "error": sanitize_database_error(exc),
            },
        )
        raise AppError(
            DATABASE_UNAVAILABLE_CODE,
            DATABASE_UNAVAILABLE_MESSAGE,
            status_code=503,
        ) from None


async def get_connection(
    database: Annotated[Database, Depends(get_database)],
) -> AsyncIterator[AsyncConnection]:
    """Yield a connection inside a transaction: commit on success, roll back on error.

    FastAPI runs request-scoped yield dependencies *after* the response is sent, so
    a write route must declare ``Depends(get_connection, scope="function")`` (or
    commit explicitly) before it can report success. Read routes can use the
    default scope.
    """
    async with _request_transaction(database) as connection:
        yield connection
