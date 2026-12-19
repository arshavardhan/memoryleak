"""Request bodies: Pydantic models with size limits (contract section 10)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.models import FaultSpec, Scope


class StartRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str | None = Field(default=None, max_length=2000)
    faults: list[FaultSpec] = Field(default_factory=list, max_length=5)
    require_approval: bool = False  # ADR 0004: pause before the validator until approved


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=1000)


class InjectFailureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    faults: list[FaultSpec] = Field(min_length=1, max_length=5)


class FlagRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)


class MemorySearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Scope
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=50)
    # ADR 0004 (Supermemory-style, local): metadata filter, minimum similarity, include expired facts
    filter: dict[str, Any] | None = None
    threshold: float | None = Field(default=None, ge=0, le=1)
    include_forgotten: bool = False


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
