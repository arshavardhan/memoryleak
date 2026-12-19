"""Evaluation: per-run scorecards and benchmark summaries. Pure functions; imports only `shared`."""

from evaluation.models import EvalReport, EvalSummary, GroundTruth, KindResult, RunScore, Thresholds
from evaluation.scoring import FAULT_WEIGHTS, PASS_SCORE, QUALITY_WEIGHTS, score_run, trace_checks
from evaluation.summary import summarize

__all__ = [
    "FAULT_WEIGHTS",
    "PASS_SCORE",
    "QUALITY_WEIGHTS",
    "EvalReport",
    "EvalSummary",
    "GroundTruth",
    "KindResult",
    "RunScore",
    "Thresholds",
    "score_run",
    "summarize",
    "trace_checks",
]
