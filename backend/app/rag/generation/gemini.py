"""Gemini text-generation adapter. SDK types never cross this boundary."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from app.core.config import Settings
from app.rag.generation.errors import (
    GenerationConfigurationError,
    GenerationFailedError,
    GenerationTimeoutError,
    GenerationUnavailableError,
)

logger = logging.getLogger("app.generation")


@dataclass(frozen=True, slots=True)
class GenerationResult:
    text: str
    model: str
    finish_reason: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    attempts: int


@runtime_checkable
class TextGenerator(Protocol):
    async def generate(
        self,
        *,
        system: str,
        user_content: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: int,
    ) -> GenerationResult: ...


def _status_code(exc: BaseException) -> int | None:
    for name in ("status_code", "code"):
        value = getattr(exc, name, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def _classify(exc: BaseException) -> tuple[type[Exception], bool]:
    """Return (error type, retryable) without exposing provider text."""
    if isinstance(exc, asyncio.TimeoutError | TimeoutError):
        return GenerationTimeoutError, True
    status = _status_code(exc)
    if status in {400, 401, 403, 404}:
        return GenerationConfigurationError, False
    if status == 429:
        return GenerationUnavailableError, True
    if status is not None and 500 <= status <= 599:
        return GenerationUnavailableError, True
    return GenerationFailedError, False


class GeminiTextGenerator:
    """Official ``google-genai`` async client behind the TextGenerator port."""

    def __init__(self, settings: Settings) -> None:
        secret = settings.gemini_api_key
        if secret is None:
            raise GenerationConfigurationError("Gemini is not configured.")
        self._api_key = secret.get_secret_value()
        self._model = settings.gemini_model
        self._max_retries = settings.gemini_max_retries
        self._timeout_seconds = settings.gemini_timeout_seconds
        self._client: Any | None = None

    async def _get_client(self) -> Any:
        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=self._api_key,
                http_options=types.HttpOptions(timeout=self._timeout_seconds),
            ).aio
        return self._client

    async def aclose(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            await client.aclose()

    async def generate(
        self,
        *,
        system: str,
        user_content: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: int,
    ) -> GenerationResult:
        from google.genai import types

        started = time.monotonic()
        deadline = started + timeout_seconds
        attempts = 0
        while attempts <= self._max_retries:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise GenerationTimeoutError("Gemini deadline exceeded.")
            attempts += 1
            try:
                client = await self._get_client()
                async with asyncio.timeout(min(timeout_seconds, remaining)):
                    response = await client.models.generate_content(
                        model=self._model,
                        contents=user_content,
                        config=types.GenerateContentConfig(
                            system_instruction=system,
                            temperature=temperature,
                            max_output_tokens=max_output_tokens,
                        ),
                    )
                return self._parse(response, attempts=attempts, started=started)
            except (GenerationConfigurationError, GenerationFailedError):
                raise
            except Exception as exc:
                error_type, retryable = _classify(exc)
                logger.warning(
                    "gemini_request_failed",
                    extra={
                        "event": "gemini_request_failed",
                        "error_type": type(exc).__name__,
                        "retryable": retryable,
                        "attempt": attempts,
                    },
                )
                if not retryable or attempts > self._max_retries:
                    raise error_type("Gemini request failed.") from None
                delay = min(2 ** (attempts - 1), 8) + random.uniform(0, 0.25)
                await asyncio.sleep(delay)

        raise GenerationUnavailableError("Gemini request failed after retries.")

    def _parse(self, response: Any, *, attempts: int, started: float) -> GenerationResult:
        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise GenerationFailedError("Gemini returned no answer.")

        finish_reason = "unknown"
        candidates = getattr(response, "candidates", None)
        if candidates:
            candidate = candidates[0]
            reason = getattr(candidate, "finish_reason", None)
            if reason is not None:
                finish_reason = getattr(reason, "name", str(reason))
        if finish_reason in {"MAX_TOKENS", "FinishReason.MAX_TOKENS"}:
            raise GenerationFailedError("Gemini output was incomplete.")
        if "SAFETY" in finish_reason or "BLOCK" in finish_reason:
            raise GenerationFailedError("Gemini blocked the response.")

        usage = getattr(response, "usage_metadata", None)
        input_tokens = getattr(usage, "prompt_token_count", None)
        output_tokens = getattr(usage, "candidates_token_count", None)
        total_tokens = getattr(usage, "total_token_count", None)

        model = getattr(response, "model_version", None) or self._model
        logger.info(
            "gemini_generation_complete",
            extra={
                "event": "gemini_generation_complete",
                "model": model,
                "finish_reason": finish_reason,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "attempts": attempts,
            },
        )
        return GenerationResult(
            text=text.strip(),
            model=model,
            finish_reason=finish_reason,
            input_tokens=input_tokens if isinstance(input_tokens, int) else None,
            output_tokens=output_tokens if isinstance(output_tokens, int) else None,
            total_tokens=total_tokens if isinstance(total_tokens, int) else None,
            attempts=attempts,
        )
