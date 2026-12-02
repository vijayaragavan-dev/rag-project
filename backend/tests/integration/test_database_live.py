"""Opt-in checks against a disposable PostgreSQL instance.

Skipped unless ``TEST_DATABASE_URL`` is set. These tests issue ``SELECT 1`` only:
they create no objects and never touch Supabase.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.db.client import create_database

LIVE_DSN = os.environ.get("TEST_DATABASE_URL")
UNREACHABLE_DSN = "postgresql+asyncpg://fake_user:fake_password@127.0.0.1:1/fake_database"

pytestmark = pytest.mark.skipif(not LIVE_DSN, reason="TEST_DATABASE_URL is not set")


def _settings(dsn: str) -> Settings:
    return Settings(_env_file=None, app_env="test", database_url=dsn)


async def test_ping_reaches_a_real_postgresql_server() -> None:
    assert LIVE_DSN is not None
    database = create_database(_settings(LIVE_DSN))
    try:
        assert await database.ping() is True
    finally:
        await database.dispose()


async def test_transaction_and_pooled_connection_run_a_statement() -> None:
    assert LIVE_DSN is not None
    database = create_database(_settings(LIVE_DSN))
    try:
        async with database.transaction() as connection:
            result = await connection.execute(text("SELECT 1"))
            assert result.scalar_one() == 1
        async with database.acquire() as connection:
            result = await connection.execute(text("SELECT 1"))
            assert result.scalar_one() == 1
        # Both blocks must return their connection to the pool, not leak it.
        engine = database.engine
        assert engine is not None
        assert engine.pool.checkedout() == 0
    finally:
        await database.dispose()


async def test_unreachable_server_reports_not_ready() -> None:
    database = create_database(_settings(UNREACHABLE_DSN))
    try:
        assert await database.ping() is False
    finally:
        await database.dispose()
