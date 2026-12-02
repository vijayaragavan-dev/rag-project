from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import AppEnv, LogFormat, LogLevel, Settings, get_settings

ENV_EXAMPLE_PATH = Path(__file__).resolve().parents[2] / ".env.example"


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)


def _env_example_keys() -> set[str]:
    keys: set[str] = set()
    for line in ENV_EXAMPLE_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, _, _ = stripped.partition("=")
        keys.add(key)
    return keys


def test_defaults_apply_without_an_env_file() -> None:
    settings = _settings()

    assert settings.app_env is AppEnv.DEVELOPMENT
    assert settings.api_v1_prefix == "/api/v1"
    assert settings.log_level is LogLevel.INFO
    assert settings.log_format is LogFormat.JSON
    assert settings.enable_api_docs is True
    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.cors_allow_credentials is False
    assert settings.security_headers_enabled is True
    assert settings.hsts_enabled is False
    assert settings.hsts_max_age_seconds == 31536000
    assert settings.request_id_header == "X-Request-ID"


def test_cors_origins_accept_comma_separated_env_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "https://one.example, https://two.example/")

    settings = _settings()

    assert settings.cors_origins == ["https://one.example", "https://two.example"]


def test_cors_origins_accept_an_explicit_list() -> None:
    settings = _settings(cors_origins=["https://app.example"])

    assert settings.cors_origins == ["https://app.example"]


def test_cors_origins_drop_duplicates() -> None:
    settings = _settings(cors_origins="https://app.example,https://app.example/")

    assert settings.cors_origins == ["https://app.example"]


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "/relative",
        "app.example",
        "https://app.example/path",
        "https://app.example?query=1",
        "https://app.example#fragment",
        "ftp://app.example",
    ],
)
def test_cors_origins_reject_invalid_values(origin: str) -> None:
    with pytest.raises(ValidationError):
        _settings(cors_origins=[origin])


def test_cors_origins_reject_an_empty_list() -> None:
    with pytest.raises(ValidationError):
        _settings(cors_origins=[])


@pytest.mark.parametrize("prefix", ["/api/v1/", "api/v1", "/"])
def test_api_v1_prefix_must_be_rooted_and_without_trailing_slash(prefix: str) -> None:
    with pytest.raises(ValidationError):
        _settings(api_v1_prefix=prefix)


def test_log_level_is_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = _settings()

    assert settings.log_level is LogLevel.DEBUG


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _settings(log_level="trace")


def test_hsts_max_age_must_be_non_negative() -> None:
    with pytest.raises(ValidationError):
        _settings(hsts_max_age_seconds=-1)


@pytest.mark.parametrize("header_name", ["", "X Request ID", "X-Request-ID:"])
def test_request_id_header_must_be_a_valid_header_name(header_name: str) -> None:
    with pytest.raises(ValidationError):
        _settings(request_id_header=header_name)


def test_startup_warnings_flag_production_docs_and_missing_hsts() -> None:
    settings = _settings(
        app_env=AppEnv.PRODUCTION,
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://project.supabase.co/auth/v1",
    )

    warnings = settings.startup_warnings()

    assert len(warnings) == 2
    assert any("documentation" in warning for warning in warnings)
    assert any("HSTS" in warning for warning in warnings)


def test_startup_warnings_are_absent_when_production_is_hardened() -> None:
    settings = _settings(
        app_env=AppEnv.PRODUCTION,
        enable_api_docs=False,
        hsts_enabled=True,
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://project.supabase.co/auth/v1",
    )

    assert settings.startup_warnings() == []


def test_startup_warnings_are_absent_outside_production() -> None:
    assert _settings(app_env=AppEnv.DEVELOPMENT).startup_warnings() == []
    assert _settings(app_env=AppEnv.TEST).startup_warnings() == []


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_env_example_matches_the_settings_model() -> None:
    expected_keys = {field_name.upper() for field_name in Settings.model_fields}

    assert ENV_EXAMPLE_PATH.is_file()
    assert _env_example_keys() == expected_keys


# Authentication configuration


def test_jwt_issuer_and_jwks_url_are_derived_from_the_project_url() -> None:
    settings = _settings(
        supabase_url="https://project.supabase.co/",
        supabase_jwt_issuer="",
    )

    assert settings.jwt_issuer == "https://project.supabase.co/auth/v1"
    assert settings.jwks_url == ("https://project.supabase.co/auth/v1/.well-known/jwks.json")


def test_explicit_issuer_wins_over_derivation() -> None:
    settings = _settings(
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://auth.example.com/",
    )

    assert settings.jwt_issuer == "https://auth.example.com"


def test_production_requires_supabase_url_and_explicit_issuer() -> None:
    with pytest.raises(ValidationError):
        _settings(app_env=AppEnv.PRODUCTION)

    with pytest.raises(ValidationError):
        _settings(
            app_env=AppEnv.PRODUCTION,
            supabase_url="https://project.supabase.co",
        )


def test_production_rejects_a_plain_http_supabase_url() -> None:
    with pytest.raises(ValidationError):
        _settings(
            app_env=AppEnv.PRODUCTION,
            supabase_url="http://project.supabase.co",
            supabase_jwt_issuer="http://project.supabase.co/auth/v1",
        )


def test_jwt_algorithms_are_parsed_and_normalized() -> None:
    settings = _settings(supabase_jwt_algorithms="rs256, ES256,RS256")

    assert settings.supabase_jwt_algorithms == ["RS256", "ES256"]


@pytest.mark.parametrize("algorithms", ["RS256,none", "HS512", ""])
def test_unsupported_jwt_algorithms_are_rejected(algorithms: str) -> None:
    with pytest.raises(ValidationError):
        _settings(supabase_jwt_algorithms=algorithms)


def test_hs256_is_rejected_in_jwks_mode() -> None:
    with pytest.raises(ValidationError):
        _settings(supabase_jwt_algorithms="HS256")


def test_hs256_mode_requires_the_secret_and_the_exact_algorithm() -> None:
    with pytest.raises(ValidationError):
        _settings(supabase_jwt_verification_mode="hs256", supabase_jwt_algorithms="HS256")

    with pytest.raises(ValidationError):
        _settings(
            supabase_jwt_verification_mode="hs256",
            supabase_jwt_algorithms="RS256,HS256",
            supabase_jwt_secret="x" * 32,
        )


def test_hs256_mode_accepts_a_long_enough_secret() -> None:
    settings = _settings(
        supabase_url="https://project.supabase.co",
        supabase_jwt_verification_mode="hs256",
        supabase_jwt_algorithms="HS256",
        supabase_jwt_secret="x" * 32,
    )

    assert settings.jwt_issuer == "https://project.supabase.co/auth/v1"


def test_jwt_secret_must_be_long_enough_and_absent_in_jwks_mode() -> None:
    with pytest.raises(ValidationError):
        _settings(
            supabase_jwt_verification_mode="hs256",
            supabase_jwt_algorithms="HS256",
            supabase_jwt_secret="short",
        )

    with pytest.raises(ValidationError):
        _settings(supabase_jwt_secret="x" * 32)


def test_production_hs256_requires_the_legacy_flag() -> None:
    base = {
        "app_env": AppEnv.PRODUCTION,
        "supabase_url": "https://project.supabase.co",
        "supabase_jwt_issuer": "https://project.supabase.co/auth/v1",
        "supabase_jwt_verification_mode": "hs256",
        "supabase_jwt_algorithms": "HS256",
        "supabase_jwt_secret": "x" * 32,
    }

    with pytest.raises(ValidationError):
        _settings(**base)

    assert _settings(**base, allow_legacy_hs256=True).allow_legacy_hs256 is True
