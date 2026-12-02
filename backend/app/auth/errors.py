"""Typed authentication failures, mapped to the HTTP contract by the dependency."""

from __future__ import annotations


class AuthenticationError(Exception):
    """Base class for failures that prevent building an authenticated identity."""


class UnauthorizedError(AuthenticationError):
    """The Authorization header is missing or not usable as a Bearer credential."""


class InvalidTokenError(AuthenticationError):
    """The token failed signature or claim validation (never detailed to clients)."""


class TokenExpiredError(AuthenticationError):
    """The token's ``exp`` or ``nbf`` is outside the configured leeway."""


class AuthUnavailableError(AuthenticationError):
    """Keys or configuration needed to verify any token are unavailable."""
