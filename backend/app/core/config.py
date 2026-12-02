"""Validated application settings for the HTTP application shell."""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, HttpUrl, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_ORIGIN_SCHEMES = frozenset({"http", "https"})
_HEADER_NAME_PATTERN = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
_ORIGIN_PATH_SEPARATOR = "/"
# The async engine only accepts the asyncpg driver, so any other scheme is a
# configuration error rather than something to rewrite silently.
_DATABASE_URL_SCHEME = "postgresql+asyncpg"

# Only these three algorithms are supported anywhere. HS256 is legacy and is
# usable only in the explicit hs256 mode; the JWKS mode is asymmetric only.
SUPPORTED_JWT_ALGORITHMS = frozenset({"RS256", "ES256", "HS256"})
ASYMMETRIC_JWT_ALGORITHMS = frozenset({"RS256", "ES256"})
JWT_MIN_SECRET_LENGTH = 32


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class LogFormat(StrEnum):
    JSON = "json"
    CONSOLE = "console"


class JwtVerificationMode(StrEnum):
    JWKS = "jwks"
    HS256 = "hs256"


def _normalize_origin(raw_origin: str) -> str:
    """Return an exact scheme://host[:port] origin or raise a validation error."""
    origin = raw_origin.strip()
    if not origin:
        raise ValueError("CORS origins must not be empty")
    if origin == "*":
        raise ValueError("CORS origins must be explicit; '*' is not allowed")

    parsed = urlsplit(origin)
    if parsed.scheme not in _ORIGIN_SCHEMES or not parsed.netloc:
        raise ValueError("CORS origins must be absolute http or https origins")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("CORS origins must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("CORS origins must not contain a query or fragment")
    if parsed.path not in ("", _ORIGIN_PATH_SEPARATOR):
        raise ValueError("CORS origins must not contain a path")

    return f"{parsed.scheme}://{parsed.netloc}"


def _validate_database_dsn(raw_value: str) -> None:
    """Reject unusable database DSNs without echoing the value.

    Every message names ``DATABASE_URL`` and nothing else: the DSN carries the
    password, so it must never reach a validation error, a log line, or a traceback.
    """
    if any(character.isspace() for character in raw_value):
        raise ValueError("DATABASE_URL must not contain whitespace")
    try:
        parsed = urlsplit(raw_value)
        # Force parsing of the bracketed host and the port: both raise ValueError,
        # and an unusable port must fail here rather than inside the engine factory
        # where the driver error could quote the whole DSN.
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("DATABASE_URL is not a valid URL") from exc
    if parsed.scheme != _DATABASE_URL_SCHEME:
        raise ValueError("DATABASE_URL must use the postgresql+asyncpg scheme")
    if not parsed.username:
        raise ValueError("DATABASE_URL must include a username")
    if not parsed.password:
        raise ValueError("DATABASE_URL must include a password")
    if not hostname:
        raise ValueError("DATABASE_URL must include a host")
    if port == 0:
        raise ValueError("DATABASE_URL must include a usable port")
    if not parsed.path.strip("/"):
        raise ValueError("DATABASE_URL must include a database name")
    if parsed.fragment:
        raise ValueError("DATABASE_URL must not contain a fragment")


class Settings(BaseSettings):
    """Environment-driven settings implemented by the application shell."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # Settings hold secrets; a validation error must show the field, not its value.
        hide_input_in_errors=True,
    )

    app_env: AppEnv = AppEnv.DEVELOPMENT
    api_v1_prefix: str = "/api/v1"
    log_level: LogLevel = LogLevel.INFO
    log_format: LogFormat = LogFormat.JSON
    enable_api_docs: bool = True
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    cors_allow_credentials: bool = False
    security_headers_enabled: bool = True
    hsts_enabled: bool = False
    hsts_max_age_seconds: int = Field(default=31536000, ge=0)
    request_id_header: str = "X-Request-ID"

    # The DSN is server-only: the API role, never a browser, and never logged.
    database_url: SecretStr | None = None
    database_worker_url: SecretStr | None = None
    database_pool_size: int = Field(default=5, ge=1, le=20)
    database_max_overflow: int = Field(default=5, ge=0, le=20)
    database_pool_timeout_seconds: int = Field(default=10, ge=1, le=60)
    database_pool_recycle_seconds: int = Field(default=1800, ge=60, le=7200)
    database_statement_cache_size: int = Field(default=0, ge=0, le=1000)
    database_command_timeout_seconds: int = Field(default=10, ge=1, le=60)
    database_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)
    database_ready_timeout_seconds: int = Field(default=2, ge=1, le=10)

    # Supabase identity and server-only service credentials. The URL is public
    # information; the secret key is not, and never leaves the backend process.
    supabase_url: HttpUrl | None = None
    supabase_secret_key: SecretStr | None = None

    # JWT verification. JWKS is the default; HS256 is a legacy opt-in.
    supabase_jwt_verification_mode: JwtVerificationMode = JwtVerificationMode.JWKS
    supabase_jwt_algorithms: Annotated[list[str], NoDecode] = ["RS256", "ES256"]
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_issuer: str = ""
    supabase_jwt_leeway_seconds: int = Field(default=60, ge=0, le=300)
    supabase_jwt_secret: SecretStr | None = None
    allow_legacy_hs256: bool = False
    supabase_jwks_cache_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    supabase_jwks_min_refresh_interval_seconds: int = Field(default=30, ge=5, le=300)
    supabase_jwks_timeout_seconds: int = Field(default=5, ge=1, le=30)

    # Upload, processing, embedding, retrieval, and generation limits. These are
    # configuration, not scattered constants; each stage reads them from settings.
    max_upload_mb: int = Field(default=20, ge=1, le=100)
    max_pdf_pages: int = Field(default=300, ge=1, le=2000)
    max_extracted_chars: int = Field(default=1_000_000, ge=1000)
    max_chunks_per_document: int = Field(default=2000, ge=1)
    max_ingest_seconds: int = Field(default=300, ge=1)
    max_ingestion_attempts: int = Field(default=3, ge=1, le=3)
    signed_url_ttl_seconds: int = Field(default=60, ge=30, le=900)
    storage_timeout_seconds: int = Field(default=10, ge=1, le=60)
    max_document_filter_ids: int = Field(default=20, ge=1, le=100)
    max_question_chars: int = Field(default=2000, ge=1)
    max_question_tokens: int = Field(default=256, ge=1, le=512)
    chunk_size_tokens: int = Field(default=220, ge=20, le=256)
    chunk_overlap_tokens: int = Field(default=40, ge=0, le=128)
    chunk_hard_cap_tokens: int = Field(default=256, ge=1, le=512)
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_model_revision: str = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
    embedding_dimension: int = Field(default=384, ge=1, le=4096)
    embedding_batch_size: int = Field(default=32, ge=1, le=512)
    retrieval_top_k: int = Field(default=8, ge=1, le=20)
    retrieval_min_similarity: float = Field(default=0.30, ge=0.0, le=1.0)
    hnsw_ef_search: int = Field(default=100, ge=1, le=1000)
    context_max_tokens: int = Field(default=6000, ge=100)
    max_citations: int = Field(default=20, ge=1, le=20)
    max_citation_snippet_chars: int = Field(default=500, ge=50)

    # Gemini answer generation. Server-only: the key never leaves this process.
    # The model is configuration, and production must verify it against the
    # configured key's model list before the first call.
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"
    gemini_timeout_seconds: int = Field(default=30, ge=1, le=180)
    gemini_max_output_tokens: int = Field(default=1024, ge=64, le=8192)
    gemini_temperature: float = Field(default=0.2, ge=0.0, le=1.0)
    gemini_max_retries: int = Field(default=2, ge=0, le=5)
    gemini_max_context_tokens: int = Field(default=6000, ge=100)

    @field_validator("app_env", "log_format", mode="before")
    @classmethod
    def _lowercase_enum_values(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _uppercase_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("api_v1_prefix")
    @classmethod
    def _validate_api_v1_prefix(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("API_V1_PREFIX must start with '/'")
        if len(value) == 1:
            raise ValueError("API_V1_PREFIX must not be the root path")
        if value.endswith("/"):
            raise ValueError("API_V1_PREFIX must not end with '/'")
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        raw_origins: Iterable[object]
        if isinstance(value, str):
            raw_origins = value.split(",")
        elif isinstance(value, list | tuple | set | frozenset):
            raw_origins = value
        else:
            return value

        origins: list[str] = []
        for raw_origin in raw_origins:
            if not isinstance(raw_origin, str):
                raise ValueError("CORS origins must be strings")
            origin = _normalize_origin(raw_origin)
            if origin not in origins:
                origins.append(origin)
        if not origins:
            raise ValueError("CORS_ORIGINS must contain at least one origin")
        return origins

    @field_validator("request_id_header")
    @classmethod
    def _validate_request_id_header(cls, value: str) -> str:
        header_name = value.strip()
        if not header_name or not _HEADER_NAME_PATTERN.fullmatch(header_name):
            raise ValueError("REQUEST_ID_HEADER must be a valid HTTP header name")
        return header_name

    @field_validator("database_url", "database_worker_url", mode="after")
    @classmethod
    def _validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw_value = value.get_secret_value().strip()
        if not raw_value:
            return None
        _validate_database_dsn(raw_value)
        return SecretStr(raw_value)

    @field_validator("supabase_jwt_algorithms", mode="before")
    @classmethod
    def _parse_jwt_algorithms(cls, value: object) -> object:
        raw_algorithms: Iterable[object]
        if isinstance(value, str):
            raw_algorithms = value.split(",")
        elif isinstance(value, list | tuple | set | frozenset):
            raw_algorithms = value
        else:
            return value

        algorithms: list[str] = []
        for raw_algorithm in raw_algorithms:
            if not isinstance(raw_algorithm, str):
                raise ValueError("SUPABASE_JWT_ALGORITHMS must be strings")
            algorithm = raw_algorithm.strip().upper()
            if algorithm not in SUPPORTED_JWT_ALGORITHMS:
                raise ValueError("SUPABASE_JWT_ALGORITHMS contains an unsupported algorithm")
            if algorithm not in algorithms:
                algorithms.append(algorithm)
        if not algorithms:
            raise ValueError("SUPABASE_JWT_ALGORITHMS must contain at least one algorithm")
        return algorithms

    @field_validator("supabase_jwt_audience")
    @classmethod
    def _validate_jwt_audience(cls, value: str) -> str:
        audience = value.strip()
        if not audience:
            raise ValueError("SUPABASE_JWT_AUDIENCE must not be empty")
        return audience

    @field_validator("supabase_jwt_issuer")
    @classmethod
    def _validate_jwt_issuer(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @field_validator("supabase_jwt_secret", mode="after")
    @classmethod
    def _validate_jwt_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw_value = value.get_secret_value().strip()
        if not raw_value:
            return None
        if len(raw_value) < JWT_MIN_SECRET_LENGTH:
            raise ValueError(
                f"SUPABASE_JWT_SECRET must be at least {JWT_MIN_SECRET_LENGTH} characters"
            )
        return SecretStr(raw_value)

    @property
    def jwt_issuer(self) -> str | None:
        """Return the exact issuer, derived from the project URL when omitted."""
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer
        if self.supabase_url is None:
            return None
        return f"{str(self.supabase_url).rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str | None:
        """Return the JWKS endpoint derived only from validated settings.

        The token's ``kid`` never influences the URL, so a token cannot steer the
        outbound request (no SSRF).
        """
        if self.supabase_url is None:
            return None
        return f"{str(self.supabase_url).rstrip('/')}/auth/v1/.well-known/jwks.json"

    @model_validator(mode="after")
    def _validate_auth_configuration(self) -> Settings:
        is_deployed = self.app_env in (AppEnv.STAGING, AppEnv.PRODUCTION)

        if self.supabase_url is not None and self.app_env is AppEnv.PRODUCTION:
            if self.supabase_url.scheme != "https":
                raise ValueError("SUPABASE_URL must use https in production")

        if self.supabase_jwt_verification_mode is JwtVerificationMode.HS256:
            if self.supabase_jwt_secret is None:
                raise ValueError("SUPABASE_JWT_SECRET is required when HS256 mode is enabled")
            if self.supabase_jwt_algorithms != ["HS256"]:
                raise ValueError(
                    "SUPABASE_JWT_ALGORITHMS must be exactly HS256 when HS256 mode is enabled"
                )
            if self.app_env is AppEnv.PRODUCTION and not self.allow_legacy_hs256:
                raise ValueError("ALLOW_LEGACY_HS256 must be true to use HS256 in production")
        else:
            if "HS256" in self.supabase_jwt_algorithms:
                raise ValueError(
                    "HS256 is not allowed in JWKS mode; set SUPABASE_JWT_VERIFICATION_MODE=hs256"
                )
            if self.supabase_jwt_secret is not None:
                raise ValueError("SUPABASE_JWT_SECRET must not be set in JWKS mode")
            if self.supabase_url is None and is_deployed:
                raise ValueError("SUPABASE_URL is required when JWKS verification is enabled")

        if is_deployed:
            if self.jwt_issuer is None:
                raise ValueError("SUPABASE_JWT_ISSUER or SUPABASE_URL is required")
            if self.app_env is AppEnv.PRODUCTION and not self.supabase_jwt_issuer:
                raise ValueError("SUPABASE_JWT_ISSUER must be set explicitly in production")
        return self

    @model_validator(mode="after")
    def _validate_pipeline_settings(self) -> Settings:
        if self.chunk_size_tokens > self.chunk_hard_cap_tokens:
            raise ValueError("CHUNK_SIZE_TOKENS must not exceed CHUNK_HARD_CAP_TOKENS")
        if self.chunk_overlap_tokens >= self.chunk_size_tokens:
            raise ValueError("CHUNK_OVERLAP_TOKENS must be smaller than CHUNK_SIZE_TOKENS")
        if self.retrieval_top_k > self.max_document_filter_ids:
            raise ValueError("RETRIEVAL_TOP_K must not exceed MAX_DOCUMENT_FILTER_IDS")
        if not self.gemini_model.strip():
            raise ValueError("GEMINI_MODEL must not be empty")
        if self.gemini_max_output_tokens >= self.gemini_max_context_tokens:
            raise ValueError(
                "GEMINI_MAX_OUTPUT_TOKENS must be smaller than GEMINI_MAX_CONTEXT_TOKENS"
            )
        return self

    @property
    def database_configured(self) -> bool:
        """Return whether a usable database URL is configured."""
        return self.database_url is not None

    def startup_warnings(self) -> list[str]:
        """Return contract warnings that must be logged at startup."""
        warnings: list[str] = []
        if self.app_env is AppEnv.PRODUCTION and self.enable_api_docs:
            warnings.append(
                "API documentation is enabled in production; set ENABLE_API_DOCS=false."
            )
        if self.app_env is AppEnv.PRODUCTION and not self.hsts_enabled:
            warnings.append("HSTS is disabled in production; set HSTS_ENABLED=true behind TLS.")
        return warnings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
