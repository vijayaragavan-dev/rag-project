from __future__ import annotations

from sqlalchemy.exc import OperationalError

from app.db.client import MAX_ERROR_CHARS, REDACTED, sanitize_database_error

PASSWORD = "sup3r-secret-value"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.signature-value"


def test_dsn_credentials_are_removed() -> None:
    exc = RuntimeError(
        "could not connect to postgresql+asyncpg://app_user:sup3r-secret-value@db.example:5432/app"
    )

    message = sanitize_database_error(exc)

    assert PASSWORD not in message
    assert "app_user" not in message
    assert message == "could not connect to [REDACTED]"


def test_the_whole_database_url_including_host_and_name_is_removed() -> None:
    exc = OSError(
        "connection failed for postgresql+asyncpg://app_user:sup3r-secret-value@db.example:5432/app"
    )

    message = sanitize_database_error(exc)

    assert "db.example" not in message
    assert "5432" not in message
    assert "/app" not in message
    assert "postgresql" not in message.lower()
    assert message == "connection failed for [REDACTED]"


def test_plain_postgres_schemes_are_redacted_too() -> None:
    for dsn in (
        f"postgresql://app_user:{PASSWORD}@db.example/app",
        f"postgres://app_user:{PASSWORD}@db.example/app",
        f"postgresql+psycopg://app_user:{PASSWORD}@db.example/app",
    ):
        message = sanitize_database_error(OSError(f"connection failed for {dsn}"))

        assert PASSWORD not in message
        assert "app_user" not in message
        assert "db.example" not in message
        assert message.count(REDACTED) == 1


def test_password_assignments_are_redacted() -> None:
    exc = OSError(f"connection failed: password={PASSWORD} host=db.example")

    message = sanitize_database_error(exc)

    assert PASSWORD not in message
    assert f"password={REDACTED}" in message


def test_pwd_assignments_are_redacted() -> None:
    exc = OSError(f"connection failed: pwd='{PASSWORD}' host=db.example")

    message = sanitize_database_error(exc)

    assert PASSWORD not in message
    assert f"pwd={REDACTED}" in message


def test_quoted_password_assignments_are_redacted_whole() -> None:
    exc = OSError(f'connection failed: password="{PASSWORD} with spaces" done')

    message = sanitize_database_error(exc)

    assert PASSWORD not in message
    assert "with spaces" not in message


def test_bearer_tokens_are_redacted() -> None:
    exc = RuntimeError(f"upstream said: Authorization: Bearer {JWT}")

    message = sanitize_database_error(exc)

    assert "Bearer" in message or "bearer" in message
    assert JWT not in message
    assert REDACTED in message


def test_bearer_only_tokens_are_redacted() -> None:
    exc = RuntimeError(f"upstream said: bearer {JWT}")

    message = sanitize_database_error(exc)

    assert JWT not in message


def test_long_messages_are_truncated() -> None:
    exc = RuntimeError("x" * (MAX_ERROR_CHARS * 4))

    message = sanitize_database_error(exc)

    assert len(message) == MAX_ERROR_CHARS


def test_redaction_happens_before_truncation() -> None:
    exc = RuntimeError(
        f"postgresql+asyncpg://app_user:{PASSWORD}@db.example/app " + "y" * (MAX_ERROR_CHARS * 2)
    )

    message = sanitize_database_error(exc)

    assert len(message) == MAX_ERROR_CHARS
    assert PASSWORD not in message
    assert "db.example" not in message
    assert message.startswith(REDACTED)


def test_multiline_messages_are_collapsed_to_one_line() -> None:
    exc = OperationalError(
        "SELECT 1",
        {},
        OSError(f"connection failed\npassword={PASSWORD}\nhost=db.example"),
    )

    message = sanitize_database_error(exc)

    assert "\n" not in message
    assert PASSWORD not in message
    assert message == message.strip()


def test_empty_messages_fall_back_to_the_exception_type() -> None:
    assert sanitize_database_error(RuntimeError()) == "RuntimeError"


def test_redacted_output_never_contains_the_password() -> None:
    exc = RuntimeError(
        f"postgresql+asyncpg://app_user:{PASSWORD}@db.example/app password={PASSWORD} "
        f"Bearer {JWT} pwd={PASSWORD}"
    )

    message = sanitize_database_error(exc)

    assert PASSWORD not in message
    assert JWT not in message
