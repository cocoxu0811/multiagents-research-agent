"""State definition for the research agent loop."""

from __future__ import annotations

from typing import Any
from typing_extensions import TypedDict


class ResearchStep(TypedDict, total=False):
    id: int
    goal: str
    tool: str
    args: dict[str, Any]
    expects: str


class StepResult(TypedDict, total=False):
    id: int
    goal: str
    tool: str
    args: dict[str, Any]
    status: str  # ok | failed | skipped
    summary: str
    error: str | None
    retries: int
    artifact_id: str | None
    state_artifact_key: str | None


class ResearchState(TypedDict, total=False):
    """Shared state flowing through the research graph.

    Full tool outputs live in `artifacts` (keyed by artifact_id); everything
    the LLM sees is a compact summary, which keeps long loops from blowing
    up the context window.
    """

    user_query: str
    session_id: str
    run_id: str

    # explore output
    catalog: dict[str, Any]

    # planner output
    plan: list[ResearchStep]
    current_index: int
    replan_count: int

    # executor output
    step_results: list[StepResult]
    artifacts: dict[str, dict[str, Any]]

    # verifier decision: next | replan | synthesize
    route: str
    approval_decision: dict[str, Any] | None

    # synthesizer output
    evidence: list[dict[str, Any]]
    chart_specs: list[dict[str, Any]]
    report: str | None

    error: str | None
