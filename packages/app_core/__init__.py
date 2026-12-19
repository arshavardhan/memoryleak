"""Application core: services and the one composition root, shared by REST, MCP and the CLI."""

from app_core.auth import create_token, read_token, token_matches
from app_core.container import Container, build_container
from app_core.evaluation_service import DEFAULT_FAULTS, EvaluationService, ground_truth
from app_core.models import (
    Check,
    Explanation,
    Health,
    InitReport,
    RunCancelAccepted,
    RunCreated,
    RunDetail,
    RunResumed,
    RunSummary,
)
from app_core.services import MemoryQueryService, QueryService, RunService
from app_core.setup import doctor, initialize, reset_demo
from app_core.version import VERSION
from evaluation import EvalReport, EvalSummary, RunScore, Thresholds

__all__ = [
    "DEFAULT_FAULTS",
    "VERSION",
    "Check",
    "Container",
    "EvalReport",
    "EvalSummary",
    "EvaluationService",
    "Explanation",
    "Health",
    "InitReport",
    "MemoryQueryService",
    "QueryService",
    "RunCancelAccepted",
    "RunCreated",
    "RunDetail",
    "RunResumed",
    "RunScore",
    "RunService",
    "RunSummary",
    "Thresholds",
    "build_container",
    "create_token",
    "doctor",
    "ground_truth",
    "initialize",
    "read_token",
    "reset_demo",
    "token_matches",
]
