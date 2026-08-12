"""Research graph: explore → plan → execute_step → verify → (next|replan|synthesize)."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from app.config import get_settings
from app.research.nodes import (
    execute_node,
    explore_node,
    human_review_node,
    plan_node,
    reject_step_node,
    route_after_plan,
    route_after_review,
    route_after_verify,
    synthesize_node,
    verify_node,
)
from app.research.state import ResearchState


def build_research_graph():
    graph = StateGraph(ResearchState)

    graph.add_node("explore", explore_node)
    graph.add_node("plan", plan_node)
    graph.add_node("execute_step", execute_node)
    graph.add_node("human_review", human_review_node)
    graph.add_node("reject_step", reject_step_node)
    graph.add_node("verify", verify_node)
    graph.add_node("synthesize", synthesize_node)

    graph.set_entry_point("explore")
    graph.add_edge("explore", "plan")
    graph.add_conditional_edges(
        "plan",
        route_after_plan,
        {
            "execute": "execute_step",
            "review": "human_review",
            "synthesize": "synthesize",
        },
    )
    graph.add_conditional_edges(
        "human_review",
        route_after_review,
        {"execute": "execute_step", "reject": "reject_step"},
    )
    graph.add_edge("reject_step", "verify")
    graph.add_edge("execute_step", "verify")
    graph.add_conditional_edges(
        "verify",
        route_after_verify,
        {
            "next": "execute_step",
            "review": "human_review",
            "replan": "plan",
            "synthesize": "synthesize",
        },
    )
    graph.add_edge("synthesize", END)

    # Checkpointer enables thread-scoped state and future human-in-the-loop interrupts
    return graph.compile(checkpointer=MemorySaver())


def recursion_limit() -> int:
    """Hard loop boundary derived from the step budget."""
    settings = get_settings()
    # Each step costs execute + verify; add explore/plan/synthesize + replans headroom
    return settings.max_research_steps * 2 + settings.max_replans * 2 + 10


research_graph = build_research_graph()
