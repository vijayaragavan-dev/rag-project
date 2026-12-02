"""Gemini settings validation and fail-closed behavior."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app
from app.rag.generation.errors import GenerationConfigurationError
from app.rag.generation.gemini import GeminiTextGenerator


def test_defaults_and_missing_key_do_not_break_app_creation() -> None:
    settings = Settings(_env_file=None, app_env="test")

    assert settings.gemini_model == "gemini-3.8-flash"
    assert settings.gemini_timeout_seconds == 30
    assert settings.gemini_max_output_tokens == 1024
    assert settings.gemini_temperature == 0.2
    assert settings.gemini_max_retries == 2
    assert settings.gemini_max_context_tokens == 6000
    assert settings.gemini_api_key is None

    app = create_app(settings)
    assert app.state.generator is None
    assert "/health" in app.openapi()["paths"]


def test_generator_refuses_to_start_without_a_key() -> None:
    settings = Settings(_env_file=None, app_env="test")

    with pytest.raises(GenerationConfigurationError):
        GeminiTextGenerator(settings)


def test_configured_generator_is_created_and_closed() -> None:
    settings = Settings(_env_file=None, app_env="test", gemini_api_key="test-only-key")

    app = create_app(settings)

    assert isinstance(app.state.generator, GeminiTextGenerator)


@pytest.mark.parametrize(
    "overrides",
    [
        {"gemini_temperature": 1.5},
        {"gemini_max_retries": 9},
        {"gemini_timeout_seconds": 0},
        {"gemini_model": "   "},
        {"gemini_max_output_tokens": 7000, "gemini_max_context_tokens": 6000},
    ],
)
def test_invalid_gemini_settings_are_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="test", **overrides)
