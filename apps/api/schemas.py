"""Request bodies: Pydantic models with size limits (contract section 10)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from shared.models import FaultSpec, Scope


class StartRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str | None = Field(default=None, max_length=2000)
    faults: list[FaultSpec] = Field(default_factory=list, max_length=5)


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


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
