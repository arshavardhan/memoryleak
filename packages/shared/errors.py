"""The one error hierarchy. Adapters map each class to one HTTP status / MCP error.

`event_flags` are copied onto the event that records the failure (observability does this).
"""

from __future__ import annotations


class MemoryLeakError(Exception):
    code = "error"
    event_flags: tuple[str, ...] = ()


class NotFound(MemoryLeakError):
    code = "not_found"


class ValidationFailed(MemoryLeakError):
    code = "validation_failed"


class ScopeViolation(MemoryLeakError):
    code = "scope_violation"


class Unauthorized(MemoryLeakError):
    code = "unauthorized"


class ProviderError(MemoryLeakError):
    """The LLM or embedding provider failed after bounded retries."""

    code = "provider_error"


class EmbeddingError(ProviderError):
    """Embedding failed or returned the wrong shape. Nothing is stored."""

    code = "embedding_error"


class SchemaInvalidError(ProviderError):
    """Model output (or a claim derived from it) did not match the expected schema."""

    code = "schema_invalid"
    event_flags = ("schema_invalid",)
