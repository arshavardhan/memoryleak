from __future__ import annotations

from shared.errors import EmbeddingError, ValidationFailed

__all__ = ["EmbeddingError", "MemoryValidationError"]


class MemoryValidationError(ValidationFailed):
    """Invalid scope, fact key, content or query."""
