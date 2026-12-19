"""DEV-ONLY STAND-IN for the backend's `shared.errors`.

ASSUMED: exceptions may carry `event_flags`; observability copies them onto the failed event.
"""

from __future__ import annotations


class MemoryLeakError(Exception):
    """Base error. `event_flags` are added to the event that records this failure."""

    event_flags: tuple[str, ...] = ()


class ProviderError(MemoryLeakError):
    """The LLM or embedding provider failed after bounded retries."""


class SchemaInvalidError(MemoryLeakError):
    """Model output (or a claim derived from it) did not match the expected schema."""

    event_flags = ("schema_invalid",)


class ValidationError(MemoryLeakError):
    """Invalid input to a domain service."""


class NotFoundError(MemoryLeakError):
    pass
