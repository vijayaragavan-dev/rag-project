from __future__ import annotations

import pytest

import app.main as main_module
from app.core.config import Settings
from app.db.client import Database, DatabaseNotConfiguredError
from app.main import create_app

FAKE_DSN = "postgresql+asyncpg://fake_user:fake_password@127.0.0.1:5432/fake_database"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"app_env": "test"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


async def test_lifespan_creates_and_disposes_the_database_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(_settings())
    database = Database(engine=None, ready_timeout_seconds=2)
    disposed: list[bool] = []

    async def record_dispose() -> None:
        disposed.append(True)

    monkeypatch.setattr(database, "dispose", record_dispose)
    monkeypatch.setattr(main_module, "create_database", lambda settings: database)

    async with app.router.lifespan_context(app):
        assert app.state.database is database

    assert disposed == [True]


@pytest.mark.parametrize("app_env", ["staging", "production"])
async def test_startup_refuses_to_run_without_a_database_url(app_env: str) -> None:
    app = create_app(
        _settings(
            app_env=app_env,
            enable_api_docs=False,
            hsts_enabled=True,
            supabase_url="https://project.supabase.co",
            supabase_jwt_issuer="https://project.supabase.co/auth/v1",
        )
    )

    with pytest.raises(DatabaseNotConfiguredError) as excinfo:
        async with app.router.lifespan_context(app):
            pass

    message = str(excinfo.value)
    assert "DATABASE_URL" in message
    assert "password" not in message.lower()
    assert "postgresql" not in message.lower()


async def test_a_configured_engine_is_disposed_on_shutdown() -> None:
    app = create_app(_settings(database_url=FAKE_DSN))

    async with app.router.lifespan_context(app):
        database: Database = app.state.database
        assert database.is_configured is True
        assert database.engine is not None

    assert database.engine is None
