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


class RunAborted(MemoryLeakError):
    """The workflow was stopped on purpose (cancelled, or over one of its limits)."""

    code = "run_aborted"


class RunCancelled(RunAborted):
    code = "run_cancelled"
    event_flags = ("cancelled",)


class RunLimitExceeded(RunAborted):
    """A per-run limit (deadline, LLM calls, tokens) was reached; ADR 0005."""

    code = "run_limit_exceeded"
    event_flags = ("limit_exceeded",)


class OrphanedRun(MemoryLeakError):
    """The process running this run stopped before it finished (found at startup)."""

    code = "orphaned_run"
    event_flags = ("orphaned",)
