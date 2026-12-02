"""Gemini adapter tests with an in-process fake SDK client."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import Settings
from app.rag.generation.errors import (
    GenerationConfigurationError,
    GenerationFailedError,
    GenerationTimeoutError,
    GenerationUnavailableError,
)
from app.rag.generation.gemini import GeminiTextGenerator, _classify


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"app_env": "test", "gemini_api_key": "test-only-secret"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


class ProviderError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__("provider detail with secret")
        self.status_code = status_code


class FakeModels:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def response(text: str = "Retention is seven years [S1].", finish: str = "STOP") -> Any:
    return SimpleNamespace(
        text=text,
        model_version="gemini-3.8-flash",
        candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name=finish))],
        usage_metadata=SimpleNamespace(
            prompt_token_count=100, candidates_token_count=20, total_token_count=120
        ),
    )


def adapter(models: FakeModels, **overrides: object) -> GeminiTextGenerator:
    generator = GeminiTextGenerator(settings(**overrides))
    generator._client = SimpleNamespace(models=models)  # noqa: SLF001
    return generator


async def _generate(generator: GeminiTextGenerator) -> Any:
    return await generator.generate(
        system="system",
        user_content="user",
        temperature=0.2,
        max_output_tokens=1024,
        timeout_seconds=5,
    )


async def test_successful_generation_parses_usage_metadata() -> None:
    models = FakeModels([response()])
    result = await _generate(adapter(models))

    assert result.text.endswith("[S1].")
    assert result.model == "gemini-3.8-flash"
    assert (result.input_tokens, result.output_tokens, result.total_tokens) == (100, 20, 120)
    assert models.calls[0]["config"].temperature == 0.2


async def test_transient_429_is_retried_with_backoff() -> None:
    models = FakeModels([ProviderError(429), ProviderError(503), response()])
    generator = adapter(models, gemini_max_retries=2)
    monkeypatched_sleep = []

    async def no_sleep(_delay: float) -> None:
        monkeypatched_sleep.append(_delay)

    import app.rag.generation.gemini as module

    original = module.asyncio.sleep
    module.asyncio.sleep = no_sleep  # type: ignore[assignment]
    try:
        result = await _generate(generator)
    finally:
        module.asyncio.sleep = original  # type: ignore[assignment]

    assert result.attempts == 3
    assert len(monkeypatched_sleep) == 2


async def test_auth_failure_is_not_retried() -> None:
    models = FakeModels([ProviderError(401), response()])
    generator = adapter(models)

    with pytest.raises(GenerationConfigurationError):
        await _generate(generator)

    assert len(models.calls) == 1


async def test_retry_exhaustion_is_unavailable() -> None:
    models = FakeModels([ProviderError(503), ProviderError(503), ProviderError(503)])
    generator = adapter(models, gemini_max_retries=2)

    import app.rag.generation.gemini as module

    original = module.asyncio.sleep

    async def no_sleep(_delay: float) -> None:
        return None

    module.asyncio.sleep = no_sleep  # type: ignore[assignment]
    try:
        with pytest.raises(GenerationUnavailableError):
            await _generate(generator)
    finally:
        module.asyncio.sleep = original  # type: ignore[assignment]


async def test_timeout_is_not_retried_indefinitely() -> None:
    async def timeout_client(**kwargs: Any) -> Any:
        raise TimeoutError()

    models = FakeModels([])
    models.generate_content = timeout_client  # type: ignore[method-assign]
    generator = adapter(models, gemini_max_retries=0)

    with pytest.raises(GenerationTimeoutError):
        await _generate(generator)


@pytest.mark.parametrize("finish", ["MAX_TOKENS", "SAFETY"])
async def test_incomplete_or_blocked_output_fails(finish: str) -> None:
    generator = adapter(FakeModels([response(finish=finish)]))

    with pytest.raises(GenerationFailedError):
        await _generate(generator)


async def test_empty_output_fails() -> None:
    generator = adapter(FakeModels([response(text="   ")]))

    with pytest.raises(GenerationFailedError):
        await _generate(generator)


def test_missing_api_key_fails_closed() -> None:
    with pytest.raises(GenerationConfigurationError):
        GeminiTextGenerator(settings(gemini_api_key=None))


def test_provider_error_classification_never_returns_the_message() -> None:
    error_type, retryable = _classify(ProviderError(429))
    assert error_type is GenerationUnavailableError
    assert retryable is True
    assert "secret" not in str(error_type("safe message"))
