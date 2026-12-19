"""Application core: services and the one composition root, shared by REST, MCP and the CLI."""

from app_core.auth import create_token, read_token, token_matches
from app_core.container import Container, build_container
from app_core.models import Check, Explanation, Health, InitReport, RunCreated, RunDetail, RunSummary
from app_core.services import MemoryQueryService, QueryService, RunService
from app_core.setup import doctor, initialize, reset_demo
from app_core.version import VERSION

__all__ = [
    "VERSION",
    "Check",
    "Container",
    "Explanation",
    "Health",
    "InitReport",
    "MemoryQueryService",
    "QueryService",
    "RunCreated",
    "RunDetail",
    "RunService",
    "RunSummary",
    "build_container",
    "create_token",
    "doctor",
    "initialize",
    "read_token",
    "reset_demo",
    "token_matches",
]
