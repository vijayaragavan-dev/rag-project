from __future__ import annotations

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings

FAKE_PASSWORD = "fake-password-not-a-real-secret"
FAKE_DSN = f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database"
FAKE_HOST = "localhost"


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_database_defaults_leave_the_shell_unconfigured() -> None:
    settings = _settings()

    assert settings.database_url is None
    assert settings.database_configured is False
    assert settings.database_pool_size == 5
    assert settings.database_max_overflow == 5
    assert settings.database_pool_timeout_seconds == 10
    assert settings.database_pool_recycle_seconds == 1800
    assert settings.database_statement_cache_size == 0
    assert settings.database_command_timeout_seconds == 10
    assert settings.database_connect_timeout_seconds == 5
    assert settings.database_ready_timeout_seconds == 2


def test_database_url_is_accepted_and_never_rendered() -> None:
    settings = _settings(database_url=FAKE_DSN)

    assert isinstance(settings.database_url, SecretStr)
    assert settings.database_url.get_secret_value() == FAKE_DSN
    assert settings.database_configured is True
    assert FAKE_PASSWORD not in repr(settings)
    assert FAKE_PASSWORD not in str(settings.model_dump())


def test_surrounding_whitespace_is_removed_from_the_database_url() -> None:
    settings = _settings(database_url=f"  {FAKE_DSN}\t")

    assert settings.database_url is not None
    assert settings.database_url.get_secret_value() == FAKE_DSN


@pytest.mark.parametrize("blank_value", ["", "   ", "\t\n "])
def test_blank_database_url_is_treated_as_unconfigured(blank_value: str) -> None:
    settings = _settings(database_url=blank_value)

    assert settings.database_url is None
    assert settings.database_configured is False


@pytest.mark.parametrize("blank_value", ["", "   "])
def test_blank_database_url_from_the_environment_is_unconfigured(
    monkeypatch: pytest.MonkeyPatch, blank_value: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", blank_value)

    settings = _settings()

    assert settings.database_url is None
    assert settings.database_configured is False


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("database_pool_size", 0),
        ("database_pool_size", 21),
        ("database_max_overflow", -1),
        ("database_max_overflow", 21),
        ("database_pool_timeout_seconds", 0),
        ("database_pool_timeout_seconds", 61),
        ("database_pool_recycle_seconds", 59),
        ("database_pool_recycle_seconds", 7201),
        ("database_statement_cache_size", -1),
        ("database_statement_cache_size", 1001),
        ("database_command_timeout_seconds", 0),
        ("database_command_timeout_seconds", 61),
        ("database_connect_timeout_seconds", 0),
        ("database_connect_timeout_seconds", 31),
        ("database_ready_timeout_seconds", 0),
        ("database_ready_timeout_seconds", 11),
    ],
)
def test_database_settings_bounds_are_enforced(field_name: str, value: int) -> None:
    with pytest.raises(ValidationError):
        _settings(**{field_name: value})


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("database_pool_size", 1),
        ("database_pool_size", 20),
        ("database_max_overflow", 0),
        ("database_max_overflow", 20),
        ("database_pool_timeout_seconds", 1),
        ("database_pool_timeout_seconds", 60),
        ("database_pool_recycle_seconds", 60),
        ("database_pool_recycle_seconds", 7200),
        ("database_statement_cache_size", 0),
        ("database_statement_cache_size", 1000),
        ("database_command_timeout_seconds", 1),
        ("database_command_timeout_seconds", 60),
        ("database_connect_timeout_seconds", 1),
        ("database_connect_timeout_seconds", 30),
        ("database_ready_timeout_seconds", 1),
        ("database_ready_timeout_seconds", 10),
    ],
)
def test_database_settings_bounds_are_inclusive(field_name: str, value: int) -> None:
    settings = _settings(**{field_name: value})

    assert getattr(settings, field_name) == value


@pytest.mark.parametrize(
    "dsn",
    [
        f"postgresql://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database",
        f"postgres://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database",
        f"postgresql+psycopg://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database",
        f"postgresql+asyncpg2://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database",
        "sqlite+aiosqlite:///fake_database.db",
    ],
)
def test_database_url_requires_the_asyncpg_scheme(dsn: str) -> None:
    with pytest.raises(ValidationError):
        _settings(database_url=dsn)


@pytest.mark.parametrize(
    "dsn",
    [
        f"postgresql+asyncpg://:{FAKE_PASSWORD}@localhost:5432/fake_database",
        "postgresql+asyncpg://fake_user@localhost:5432/fake_database",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@/fake_database",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:5432",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:5432/",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database#frag",
    ],
)
def test_database_url_requires_every_component(dsn: str) -> None:
    with pytest.raises(ValidationError):
        _settings(database_url=dsn)


@pytest.mark.parametrize(
    "dsn",
    [
        f"postgresql://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database",
        f"postgresql+psycopg://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database",
        "postgresql+asyncpg://fake_user@localhost:5432/fake_database",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:5432/fake_database#frag",
    ],
)
def test_database_url_errors_name_the_variable_without_the_value(dsn: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        _settings(database_url=dsn)

    message = str(excinfo.value)
    assert "DATABASE_URL" in message
    assert FAKE_PASSWORD not in message
    assert "fake_user" not in message
    assert FAKE_HOST not in message
    assert dsn not in message


def test_database_url_validation_errors_hide_the_environment_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", f"postgresql://fake_user:{FAKE_PASSWORD}@localhost/db")

    with pytest.raises(ValidationError) as excinfo:
        _settings()

    message = str(excinfo.value)
    assert "DATABASE_URL" in message
    assert FAKE_PASSWORD not in message
    assert "fake_user" not in message
    assert "input_value" not in message


@pytest.mark.parametrize(
    "dsn",
    [
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:not-a-port/fake_database",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:99999/fake_database",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@local host:5432/fake_database",
        f"postgresql+asyncpg://fake_user:{FAKE_PASSWORD}@localhost:0/fake_database",
    ],
)
def test_an_unparseable_host_or_port_is_rejected_without_echoing_the_value(dsn: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        _settings(database_url=dsn)

    message = str(excinfo.value)
    assert "DATABASE_URL" in message
    assert FAKE_PASSWORD not in message
    assert dsn not in message
