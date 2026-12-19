"""Root cause, run graph and dashboard read models: pure functions over recorded events
(imports only `shared`)."""

from causal_analysis.graph import build_graph
from causal_analysis.insights import (
    FAULT_LABELS,
    describe_event,
    event_detail,
    failure_impact,
    fault_label,
    run_lineage,
    summarize_root_cause,
)
from causal_analysis.root_cause import analyze_run

__all__ = [
    "FAULT_LABELS",
    "analyze_run",
    "build_graph",
    "describe_event",
    "event_detail",
    "failure_impact",
    "fault_label",
    "run_lineage",
    "summarize_root_cause",
]
