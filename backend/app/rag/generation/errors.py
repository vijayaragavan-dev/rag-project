"""Typed generation failures mapped to the API error catalog."""


class GenerationError(Exception):
    """Base class for failures that must not expose provider internals."""


class GenerationConfigurationError(GenerationError):
    """No key, invalid key, unsupported model, or malformed request."""


class GenerationTimeoutError(GenerationError):
    """The provider deadline was exceeded."""


class GenerationUnavailableError(GenerationError):
    """Rate limit, quota, network, or provider service failure after retries."""


class GenerationFailedError(GenerationError):
    """Empty, malformed, blocked, or incomplete provider output."""


class InvalidCitationError(GenerationError):
    """The model cited an identifier that was not supplied in the context."""
