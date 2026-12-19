from __future__ import annotations

from shared.errors import MemoryLeakError, ValidationFailed


class InjectedToolError(MemoryLeakError):
    """Raised by the `tool_error` fault in place of a real tool failure."""

    event_flags = ("injected",)


class UnknownFaultError(ValidationFailed):
    """A FaultSpec names a kind with no registered handler, or has invalid params."""
