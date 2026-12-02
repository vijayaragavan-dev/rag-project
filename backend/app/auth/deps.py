"""FastAPI dependencies that establish the authenticated identity."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, Request

from app.auth.context import AuthContext
from app.auth.errors import (
    AuthUnavailableError,
    InvalidTokenError,
    TokenExpiredError,
    UnauthorizedError,
)
from app.auth.verifier import JwtVerifier, extract_bearer_token
from app.core.errors import AppError

logger = logging.getLogger("app.auth")

UNAUTHORIZED_CODE = "unauthorized"
UNAUTHORIZED_MESSAGE = "Authentication is required."
INVALID_TOKEN_CODE = "invalid_token"
INVALID_TOKEN_MESSAGE = "The authentication token is invalid."
TOKEN_EXPIRED_CODE = "token_expired"
TOKEN_EXPIRED_MESSAGE = "The authentication token has expired."
AUTH_UNAVAILABLE_CODE = "auth_unavailable"
AUTH_UNAVAILABLE_MESSAGE = "Authentication is temporarily unavailable."

BEARER_CHALLENGE = {"WWW-Authenticate": "Bearer"}


def _unauthorized() -> AppError:
    return AppError(
        UNAUTHORIZED_CODE,
        UNAUTHORIZED_MESSAGE,
        status_code=401,
        headers=BEARER_CHALLENGE,
    )


def get_jwt_verifier(request: Request) -> JwtVerifier:
    verifier = getattr(request.app.state, "auth_verifier", None)
    if not isinstance(verifier, JwtVerifier):
        raise AppError(
            AUTH_UNAVAILABLE_CODE,
            AUTH_UNAVAILABLE_MESSAGE,
            status_code=503,
        )
    return verifier


async def get_auth_context(
    request: Request,
    verifier: Annotated[JwtVerifier, Depends(get_jwt_verifier)],
) -> AuthContext:
    """Verify the Bearer token before any protected business logic runs.

    Every failure is translated here so routes and services never handle
    cryptographic or provider exceptions.
    """
    try:
        token = extract_bearer_token(request.headers.getlist("authorization"))
        return await verifier.verify(token)
    except UnauthorizedError as exc:
        raise _unauthorized() from exc
    except TokenExpiredError as exc:
        raise AppError(
            TOKEN_EXPIRED_CODE,
            TOKEN_EXPIRED_MESSAGE,
            status_code=401,
            headers=BEARER_CHALLENGE,
        ) from exc
    except InvalidTokenError as exc:
        raise AppError(
            INVALID_TOKEN_CODE,
            INVALID_TOKEN_MESSAGE,
            status_code=401,
            headers=BEARER_CHALLENGE,
        ) from exc
    except AuthUnavailableError as exc:
        logger.warning(
            "auth_keys_unavailable",
            extra={"event": "auth_keys_unavailable", "error_type": type(exc).__name__},
        )
        raise AppError(
            AUTH_UNAVAILABLE_CODE,
            AUTH_UNAVAILABLE_MESSAGE,
            status_code=503,
        ) from exc


AuthContextDep = Annotated[AuthContext, Depends(get_auth_context)]
