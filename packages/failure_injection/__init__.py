"""Controlled fault injection for sandbox runs (contract section 8)."""

from failure_injection.errors import InjectedToolError, UnknownFaultError
from failure_injection.handlers import FaultHandler, register, registered_kinds
from failure_injection.plan import FaultPlan
from shared.models import FaultKind, FaultSpec

__all__ = [
    "FaultHandler",
    "FaultKind",
    "FaultPlan",
    "FaultSpec",
    "InjectedToolError",
    "UnknownFaultError",
    "register",
    "registered_kinds",
]
