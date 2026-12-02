"""FastAPI application factory, middleware registration, and lifespan."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.middleware import RequestIdMiddleware, SecurityHeadersMiddleware
from app.api.routes import answers, documents, health, readiness, retrieval
from app.auth.verifier import JwtVerifier
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.db.client import create_database
from app.rag.embeddings.service import EmbeddingService
from app.rag.generation.gemini import GeminiTextGenerator
from app.services.ingestion import IngestionScheduler
from app.storage.supabase_storage import SupabaseStorageAdapter

APP_TITLE: Final = "Enterprise AI Knowledge Assistant API"
APP_VERSION: Final = "0.1.0"

CORS_ALLOWED_METHODS: Final[tuple[str, ...]] = ("GET", "POST", "DELETE", "OPTIONS")
CORS_STATIC_REQUEST_HEADERS: Final[tuple[str, ...]] = ("Authorization", "Content-Type")
CORS_STATIC_EXPOSED_HEADERS: Final[tuple[str, ...]] = ("Retry-After", "Location")
CORS_MAX_AGE_SECONDS: Final = 600


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application shell; no network, model, or database work happens here."""
    app_settings = settings if settings is not None else get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging(app_settings)
        startup_logger = logging.getLogger("app.startup")
        # Building the engine is lazy: a database outage must not stop /health.
        # Readiness is the gate, so no connection is opened during startup. A
        # missing DSN is fatal in staging/production, where it is a deploy error.
        database = create_database(app_settings)
        app.state.database = database
        startup_logger.info(
            "application_started",
            extra={
                "event": "application_started",
                "app_env": app_settings.app_env.value,
                "api_v1_prefix": app_settings.api_v1_prefix,
            },
        )
        if not database.is_configured:
            startup_logger.warning(
                "database_not_configured",
                extra={"event": "database_not_configured"},
            )
        # A key prefetch is bounded by SUPABASE_JWKS_TIMEOUT_SECONDS and never
        # prevents startup: an authentication outage is a 503, not a crash loop.
        await app.state.auth_verifier.prefetch()
        scheduler = getattr(app.state, "ingestion_scheduler", None)
        if isinstance(scheduler, IngestionScheduler) and app.state.storage is not None:
            recovered = await scheduler.recover()
            if recovered:
                startup_logger.info(
                    "ingestion_recovery_scheduled",
                    extra={"event": "ingestion_recovery_scheduled", "count": recovered},
                )
        for warning in app_settings.startup_warnings():
            startup_logger.warning(warning, extra={"event": "startup_warning"})
        try:
            yield
        finally:
            worker = getattr(app.state, "worker_database", None)
            if worker is not None:
                await worker.dispose()
            scheduler = getattr(app.state, "ingestion_scheduler", None)
            if isinstance(scheduler, IngestionScheduler):
                await scheduler.shutdown()
            generator = getattr(app.state, "generator", None)
            if isinstance(generator, GeminiTextGenerator):
                await generator.aclose()
            await database.dispose()
            startup_logger.info("application_stopped", extra={"event": "application_stopped"})

    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        debug=False,
        lifespan=lifespan,
        docs_url="/docs" if app_settings.enable_api_docs else None,
        redoc_url="/redoc" if app_settings.enable_api_docs else None,
        openapi_url="/openapi.json" if app_settings.enable_api_docs else None,
    )
    app.state.settings = app_settings
    # Constructing the verifier does no I/O; key retrieval happens on prefetch or
    # on demand, so app creation stays cheap in tests.
    app.state.auth_verifier = JwtVerifier(app_settings)
    # Storage stays absent when the server-only secret is not configured; the
    # upload/download routes then fail with a 503 rather than a silent fallback.
    app.state.storage = None
    if app_settings.supabase_url is not None and app_settings.supabase_secret_key is not None:
        app.state.storage = SupabaseStorageAdapter(app_settings)
    # The worker role has write access to chunks; the request role does not.
    app.state.worker_database = None
    if app_settings.database_worker_url is not None:
        app.state.worker_database = create_database(
            app_settings, dsn_override=app_settings.database_worker_url
        )
    # Lazy: no model download or inference happens at application startup.
    app.state.embeddings = EmbeddingService(app_settings)
    # No client is constructed when the key is absent: /health and retrieval
    # keep working, while answer generation fails closed with a 503.
    app.state.generator = None
    if app_settings.gemini_api_key is not None:
        app.state.generator = GeminiTextGenerator(app_settings)

    app.state.ingestion_scheduler = IngestionScheduler(
        database_factory=lambda: app.state.worker_database or app.state.database,
        storage_factory=lambda: app.state.storage,
        embeddings_factory=lambda: app.state.embeddings,
        settings=app_settings,
    )

    # Starlette applies middleware in reverse registration order (last added is outermost).
    app.add_middleware(SecurityHeadersMiddleware, settings=app_settings)
    app.add_middleware(RequestIdMiddleware, settings=app_settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(app_settings.cors_origins),
        allow_credentials=app_settings.cors_allow_credentials,
        allow_methods=list(CORS_ALLOWED_METHODS),
        allow_headers=[*CORS_STATIC_REQUEST_HEADERS, app_settings.request_id_header],
        expose_headers=[app_settings.request_id_header, *CORS_STATIC_EXPOSED_HEADERS],
        max_age=CORS_MAX_AGE_SECONDS,
    )

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(readiness.router)
    app.include_router(documents.router, prefix=app_settings.api_v1_prefix)
    app.include_router(retrieval.router, prefix=app_settings.api_v1_prefix)
    app.include_router(answers.router, prefix=app_settings.api_v1_prefix)
    return app


app = create_app()
