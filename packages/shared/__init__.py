"""Shared kernel: models, ports, settings, errors, redaction. Imports nothing from the project."""

from shared.errors import (
    EmbeddingError,
    MemoryLeakError,
    NotFound,
    ProviderError,
    SchemaInvalidError,
    ScopeViolation,
    Unauthorized,
    ValidationFailed,
)
from shared.redaction import redact
from shared.settings import Settings

__all__ = [
    "EmbeddingError",
    "MemoryLeakError",
    "NotFound",
    "ProviderError",
    "SchemaInvalidError",
    "ScopeViolation",
    "Settings",
    "Unauthorized",
    "ValidationFailed",
    "redact",
]
