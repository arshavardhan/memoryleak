from __future__ import annotations

from shared.errors import MemoryLeakError, ValidationError


class InjectedToolError(MemoryLeakError):
    """Raised by the `tool_error` fault in place of a real tool failure."""

    event_flags = ("injected",)


class UnknownFaultError(ValidationError):
    """A FaultSpec names a kind with no registered handler, or has invalid params."""
