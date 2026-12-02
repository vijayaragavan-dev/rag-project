"""Centralized async PostgreSQL connection management.

This module owns the single engine for the application process. It deliberately
contains no ORM mapping and no SQL beyond the readiness ``SELECT 1``: the milestone
that owns data access adds repositories on top of these primitives.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.core.config import AppEnv, Settings

logger = logging.getLogger("app.database")

APPLICATION_NAME: Final = "enterprise-ai-knowledge-assistant"
READINESS_STATEMENT: Final = "SELECT 1"
REDACTED: Final = "[REDACTED]"
MAX_ERROR_CHARS: Final = 500

# A missing DSN is a deployment error in these environments, not a local default.
_DSN_REQUIRED_ENVS: Final[frozenset[AppEnv]] = frozenset({AppEnv.STAGING, AppEnv.PRODUCTION})

# A database URL is never logged, not even without credentials: the host, port, and
# database name are internal topology. scheme://user:password@host/db -> [REDACTED].
_DATABASE_URL_PATTERN: Final = re.compile(r"(?i)\bpostgres(?:ql)?(?:\+[a-z0-9_]+)?://\S*")
_PASSWORD_ASSIGNMENT_PATTERN: Final = re.compile(
    r"(?i)\b(password|pwd)\s*=\s*(?:'[^']*'|\"[^\"]*\"|[^\s,;&]+)"
)
_BEARER_TOKEN_PATTERN: Final = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+")
_JWT_PATTERN: Final = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*")


class DatabaseNotConfiguredError(RuntimeError):
    """Raised when the database client has no engine to work with."""


def _redact_url(match: re.Match[str]) -> str:
    return REDACTED


def _redact_assignment(match: re.Match[str]) -> str:
    return f"{match.group(1)}={REDACTED}"


def _redact_bearer(match: re.Match[str]) -> str:
    return f"{match.group(1)} {REDACTED}"


def sanitize_database_error(exc: BaseException) -> str:
    """Return a single-line, credential-free description of a database error.

    Provider and driver errors can embed the DSN (and therefore the password) in
    their message. Only this sanitized text may reach a log sink; the exception
    object itself is never logged with ``exc_info``.
    """
    message = str(exc).strip() or type(exc).__name__
    message = _DATABASE_URL_PATTERN.sub(_redact_url, message)
    message = _PASSWORD_ASSIGNMENT_PATTERN.sub(_redact_assignment, message)
    message = _BEARER_TOKEN_PATTERN.sub(_redact_bearer, message)
    message = _JWT_PATTERN.sub(REDACTED, message)
    # Collapse whitespace so a multi-line driver error cannot forge console log lines.
    message = " ".join(message.split())
    return message[:MAX_ERROR_CHARS]


class Database:
    """Process-wide async engine plus the pool primitives derived from it."""

    def __init__(self, *, engine: AsyncEngine | None, ready_timeout_seconds: int) -> None:
        self._engine = engine
        self._ready_timeout_seconds = ready_timeout_seconds

    @property
    def is_configured(self) -> bool:
        """Return whether this client currently has an engine to serve requests.

        Derived from the engine rather than cached so a disposed client is reported
        as unavailable instead of failing later with an internal error.
        """
        return self._engine is not None

    @property
    def engine(self) -> AsyncEngine | None:
        """Return the engine, or ``None`` before creation and after disposal."""
        return self._engine

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[AsyncConnection]:
        """Check out a pooled connection for the duration of the block."""
        async with self._require_engine().connect() as connection:
            yield connection

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncConnection]:
        """Run the block in one transaction: commit on success, roll back on error."""
        async with self._require_engine().begin() as connection:
            yield connection

    async def ping(self) -> bool:
        """Return whether ``SELECT 1`` succeeds inside the readiness deadline.

        Successful probes are not logged: orchestrators call them continuously.
        """
        if self._engine is None:
            return False
        try:
            async with asyncio.timeout(self._ready_timeout_seconds):
                async with self.acquire() as connection:
                    await connection.execute(text(READINESS_STATEMENT))
        except Exception as exc:
            logger.warning(
                "database_ping_failed",
                extra={
                    "event": "database_ping_failed",
                    "error_type": type(exc).__name__,
                    "error": sanitize_database_error(exc),
                },
            )
            return False
        return True

    async def dispose(self) -> None:
        """Close the pool at most once; safe to call repeatedly."""
        engine = self._engine
        if engine is None:
            return
        self._engine = None
        await engine.dispose()
        logger.info("database_disposed", extra={"event": "database_disposed"})

    def _require_engine(self) -> AsyncEngine:
        if self._engine is None:
            raise DatabaseNotConfiguredError("The database client is not available.")
        return self._engine


def create_database(settings: Settings, *, dsn_override: SecretStr | None = None) -> Database:
    """Build the database client for the process; no connection is opened here."""
    database_url = dsn_override if dsn_override is not None else settings.database_url
    if database_url is None:
        if settings.app_env in _DSN_REQUIRED_ENVS:
            raise DatabaseNotConfiguredError(
                "DATABASE_URL must be set when APP_ENV is staging or production."
            )
        return Database(
            engine=None,
            ready_timeout_seconds=settings.database_ready_timeout_seconds,
        )

    try:
        engine = create_async_engine(
            database_url.get_secret_value(),
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout_seconds,
            pool_recycle=settings.database_pool_recycle_seconds,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={
                "timeout": settings.database_connect_timeout_seconds,
                "command_timeout": settings.database_command_timeout_seconds,
                "statement_cache_size": settings.database_statement_cache_size,
                "prepared_statement_cache_size": settings.database_statement_cache_size,
                "server_settings": {"application_name": APPLICATION_NAME},
            },
        )
    except Exception:
        # The validator rejects malformed DSNs first, so this is a last line of
        # defence: driver/factory errors can quote the whole URL, password included.
        raise DatabaseNotConfiguredError(
            "DATABASE_URL could not be used to build the database engine."
        ) from None
    return Database(engine=engine, ready_timeout_seconds=settings.database_ready_timeout_seconds)
