from __future__ import annotations

from shared.errors import ProviderError, ValidationError


class EmbeddingError(ProviderError):
    """Embedding failed (after bounded retries) or returned the wrong shape. Nothing is stored."""


class MemoryValidationError(ValidationError):
    """Invalid scope, fact key, content or query."""
