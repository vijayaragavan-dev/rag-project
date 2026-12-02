from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any, cast

import pytest
from sqlalchemy.exc import ArgumentError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db import client as db_client
from app.db.client import (
    APPLICATION_NAME,
    READINESS_STATEMENT,
    Database,
    DatabaseNotConfiguredError,
    create_database,
)

FAKE_DSN = "postgresql+asyncpg://fake_user:fake_password@localhost:5432/fake_database"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"app_env": "test"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


class _FakeConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, statement: object) -> None:
        self.statements.append(str(statement))


class _FakeEngine:
    def __init__(self) -> None:
        self.dispose_calls = 0

    async def dispose(self) -> None:
        self.dispose_calls += 1


SENTINEL_CONNECTION = object()


class _RecordingEngine:
    """Fake engine that records whether a block opened a transaction or a connection."""

    def __init__(self, events: list[str]) -> None:
        self.events = events

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[object]:
        self.events.append("begin")
        yield SENTINEL_CONNECTION

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[object]:
        self.events.append("connect")
        yield SENTINEL_CONNECTION


def test_engine_factory_errors_do_not_echo_the_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_factory(*args: object, **kwargs: object) -> object:
        raise ArgumentError(f"Could not parse SQLAlchemy URL from string '{FAKE_DSN}'")

    monkeypatch.setattr(db_client, "create_async_engine", failing_factory)

    with pytest.raises(DatabaseNotConfiguredError) as excinfo:
        create_database(_settings(database_url=FAKE_DSN))

    message = str(excinfo.value)
    assert "DATABASE_URL" in message
    assert "fake_password" not in message
    # The original error must not be chained into the traceback: it quotes the DSN.
    assert excinfo.value.__cause__ is None


def _acquire_returning(
    connection: object,
) -> Callable[[Database], AbstractAsyncContextManager[Any]]:
    @asynccontextmanager
    async def acquire(self: Database) -> AsyncIterator[object]:
        yield connection

    return acquire


def _acquire_raising(exc: BaseException) -> Callable[[Database], AbstractAsyncContextManager[Any]]:
    @asynccontextmanager
    async def acquire(self: Database) -> AsyncIterator[object]:
        raise exc
        yield  # pragma: no cover - keeps the function an async generator

    return acquire


def test_missing_url_without_a_database_client_is_allowed_in_development() -> None:
    database = create_database(_settings(app_env="development"))

    assert database.is_configured is False
    assert database.engine is None


@pytest.mark.parametrize("app_env", ["staging", "production"])
def test_missing_url_fails_fast_outside_development(app_env: str) -> None:
    with pytest.raises(RuntimeError) as excinfo:
        create_database(
            Settings(
                _env_file=None,
                app_env=app_env,
                enable_api_docs=False,
                hsts_enabled=True,
                supabase_url="https://project.supabase.co",
                supabase_jwt_issuer="https://project.supabase.co/auth/v1",
            )
        )

    message = str(excinfo.value)
    assert "DATABASE_URL" in message
    assert "postgresql" not in message.lower()
    assert "password" not in message.lower()


async def test_unconfigured_ping_is_false_without_network_access() -> None:
    database = create_database(_settings())

    assert await database.ping() is False


async def test_unconfigured_acquire_and_transaction_raise() -> None:
    database = create_database(_settings())

    with pytest.raises(DatabaseNotConfiguredError):
        async with database.acquire():
            pytest.fail("an unconfigured client must not yield a connection")

    with pytest.raises(DatabaseNotConfiguredError):
        async with database.transaction():
            pytest.fail("an unconfigured client must not yield a connection")


async def test_configured_engine_uses_the_expected_driver_and_pool_settings() -> None:
    database = create_database(
        _settings(
            database_url=FAKE_DSN,
            database_pool_size=7,
            database_max_overflow=3,
            database_pool_timeout_seconds=11,
            database_pool_recycle_seconds=90,
        )
    )
    try:
        engine = database.engine
        assert database.is_configured is True
        assert engine is not None
        assert engine.dialect.name == "postgresql"
        assert engine.dialect.driver == "asyncpg"
        assert engine.url.drivername == "postgresql+asyncpg"
        assert engine.pool.size() == 7
        assert engine.pool._max_overflow == 3
        assert engine.pool._timeout == 11
        assert engine.pool._recycle == 90
        assert engine.sync_engine.hide_parameters is True
    finally:
        await database.dispose()


async def test_transaction_uses_engine_begin_so_writes_commit() -> None:
    events: list[str] = []
    database = Database(engine=cast(AsyncEngine, _RecordingEngine(events)), ready_timeout_seconds=2)

    async with database.transaction() as connection:
        assert connection is SENTINEL_CONNECTION

    assert events == ["begin"]


async def test_acquire_uses_a_plain_pooled_connection() -> None:
    events: list[str] = []
    database = Database(engine=cast(AsyncEngine, _RecordingEngine(events)), ready_timeout_seconds=2)

    async with database.acquire() as connection:
        assert connection is SENTINEL_CONNECTION

    assert events == ["connect"]


async def test_dispose_reports_the_client_as_no_longer_configured() -> None:
    database = Database(engine=cast(AsyncEngine, _FakeEngine()), ready_timeout_seconds=2)
    assert database.is_configured is True

    await database.dispose()

    assert database.is_configured is False


async def test_create_database_builds_the_documented_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    disposed: list[bool] = []

    class _StubEngine:
        async def dispose(self) -> None:
            disposed.append(True)

    def fake_create_async_engine(url: str, **kwargs: object) -> object:
        captured["url"] = url
        captured.update(kwargs)
        return _StubEngine()

    monkeypatch.setattr("app.db.client.create_async_engine", fake_create_async_engine)

    database = create_database(
        _settings(
            database_url=FAKE_DSN,
            database_connect_timeout_seconds=4,
            database_command_timeout_seconds=9,
            database_statement_cache_size=0,
            database_ready_timeout_seconds=3,
        )
    )
    await database.dispose()

    assert captured["url"] == FAKE_DSN
    assert captured["pool_size"] == 5
    assert captured["max_overflow"] == 5
    assert captured["pool_timeout"] == 10
    assert captured["pool_recycle"] == 1800
    assert captured["pool_pre_ping"] is True
    assert captured["hide_parameters"] is True
    assert captured["connect_args"] == {
        "timeout": 4,
        "command_timeout": 9,
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "server_settings": {"application_name": APPLICATION_NAME},
    }
    assert disposed == [True]


async def test_ping_is_true_when_select_one_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _FakeConnection()
    monkeypatch.setattr(Database, "acquire", _acquire_returning(connection))
    database = create_database(_settings(database_url=FAKE_DSN))
    try:
        assert await database.ping() is True
        assert connection.statements == [READINESS_STATEMENT]
    finally:
        await database.dispose()


async def test_ping_is_false_on_a_sqlalchemy_error(monkeypatch: pytest.MonkeyPatch) -> None:
    exc = OperationalError("SELECT 1", {}, OSError("connection refused"))
    monkeypatch.setattr(Database, "acquire", _acquire_raising(exc))
    database = create_database(_settings(database_url=FAKE_DSN))
    try:
        assert await database.ping() is False
    finally:
        await database.dispose()


async def test_ping_is_false_on_an_os_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Database, "acquire", _acquire_raising(OSError("network unreachable")))
    database = create_database(_settings(database_url=FAKE_DSN))
    try:
        assert await database.ping() is False
    finally:
        await database.dispose()


async def test_ping_is_false_when_the_probe_exceeds_the_readiness_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @asynccontextmanager
    async def slow_acquire(self: Database) -> AsyncIterator[object]:
        await asyncio.sleep(10)
        yield object()

    monkeypatch.setattr(Database, "acquire", slow_acquire)
    database = create_database(_settings(database_url=FAKE_DSN, database_ready_timeout_seconds=1))
    try:
        started = time.monotonic()
        assert await database.ping() is False
        # The configured deadline is 1 s; anything near 4 s means it is not enforced.
        assert time.monotonic() - started < 2
    finally:
        await database.dispose()


async def test_ping_failure_logs_a_sanitized_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    exc = OSError(
        "cannot connect to postgresql+asyncpg://fake_user:fake_password@localhost:5432/"
        "fake_database: password authentication failed"
    )
    monkeypatch.setattr(Database, "acquire", _acquire_raising(exc))
    database = create_database(_settings(database_url=FAKE_DSN))
    try:
        with caplog.at_level(logging.WARNING, logger="app.database"):
            assert await database.ping() is False
    finally:
        await database.dispose()

    failure = next(
        record for record in caplog.records if record.getMessage() == "database_ping_failed"
    )
    assert failure.event == "database_ping_failed"  # type: ignore[attr-defined]
    assert failure.error_type == "OSError"  # type: ignore[attr-defined]
    assert "fake_password" not in failure.error  # type: ignore[attr-defined]
    assert "localhost" not in failure.error  # type: ignore[attr-defined]
    assert "fake_database" not in failure.error  # type: ignore[attr-defined]
    assert "[REDACTED]" in failure.error  # type: ignore[attr-defined]
    assert failure.exc_info is None


async def test_ping_success_does_not_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(Database, "acquire", _acquire_returning(_FakeConnection()))
    database = create_database(_settings(database_url=FAKE_DSN))
    try:
        with caplog.at_level(logging.DEBUG, logger="app.database"):
            assert await database.ping() is True
            # Asserted before disposal: dispose() legitimately logs database_disposed.
            assert [record.getMessage() for record in caplog.records] == []
    finally:
        await database.dispose()


async def test_dispose_closes_the_engine_once() -> None:
    engine = _FakeEngine()
    database = Database(engine=cast(AsyncEngine, engine), ready_timeout_seconds=2)

    await database.dispose()
    await database.dispose()

    assert engine.dispose_calls == 1
    assert database.engine is None


async def test_dispose_on_an_unconfigured_client_is_a_no_op() -> None:
    database = create_database(_settings())

    await database.dispose()
    await database.dispose()

    assert database.engine is None
