"""Artifact persistence and human-review interrupt tests."""

from __future__ import annotations

import json
import asyncio
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command

from app.research.nodes import human_review_node, route_after_review
from app.research.state import ResearchState
from app.services.artifact_service import ArtifactStore


def test_artifact_json_round_trip(tmp_path: Path):
    store = ArtifactStore(tmp_path)
    record = store.save_json(
        "session_1",
        "run_1_step_1",
        {"columns": ["amount"], "data": [{"amount": 10}]},
        name="查询结果",
        kind="tool_result",
        step_id=1,
        tool="run_sql",
    )

    assert record.size_bytes > 0
    listed = store.list("session_1")
    assert listed[0]["artifact_id"] == "run_1_step_1"
    assert listed[0]["download_url"].endswith("/run_1_step_1/download")

    path, metadata = store.resolve("session_1", "run_1_step_1")
    assert json.loads(path.read_text())["data"][0]["amount"] == 10
    assert metadata["step_id"] == 1


def test_artifact_rejects_path_traversal(tmp_path: Path):
    store = ArtifactStore(tmp_path)
    with pytest.raises(ValueError):
        store.save_json(
            "../escape",
            "artifact",
            {},
            name="bad",
            kind="tool_result",
        )


def test_register_existing_requires_session_directory(tmp_path: Path):
    store = ArtifactStore(tmp_path)
    outside = tmp_path / "other" / "output.csv"
    outside.parent.mkdir()
    outside.write_text("a\n1\n")

    with pytest.raises(ValueError, match="outside"):
        store.register_existing(
            "session_1",
            "file_1",
            "other/output.csv",
            name="output.csv",
        )


def test_python_step_interrupts_and_resumes_with_rejection():
    graph = StateGraph(ResearchState)
    graph.add_node("review", human_review_node)
    graph.set_entry_point("review")
    graph.add_conditional_edges(
        "review",
        route_after_review,
        {"execute": END, "reject": END},
    )
    compiled = graph.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "approval-test"}}
    state: ResearchState = {
        "session_id": "session_1",
        "run_id": "run_1",
        "user_query": "custom analysis",
        "plan": [
            {
                "id": 1,
                "goal": "执行自定义统计",
                "tool": "run_python_sandbox",
                "args": {"code": "print('ok')"},
                "expects": "统计结果",
            }
        ],
        "current_index": 0,
    }

    interrupted = asyncio.run(compiled.ainvoke(state, config))
    assert interrupted["__interrupt__"]
    payload = interrupted["__interrupt__"][0].value
    assert payload["step_id"] == 1
    assert payload["code"] == "print('ok')"

    resumed = asyncio.run(
        compiled.ainvoke(Command(resume={"approved": False}), config)
    )
    assert resumed["approval_decision"]["approved"] is False


def test_python_approval_can_replace_code():
    graph = StateGraph(ResearchState)
    graph.add_node("review", human_review_node)
    graph.set_entry_point("review")
    graph.add_edge("review", END)
    compiled = graph.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "approval-edit-test"}}
    state: ResearchState = {
        "session_id": "session_1",
        "run_id": "run_1",
        "user_query": "custom analysis",
        "plan": [
            {
                "id": 1,
                "goal": "执行自定义统计",
                "tool": "run_python_sandbox",
                "args": {"code": "print('old')"},
            }
        ],
        "current_index": 0,
    }

    asyncio.run(compiled.ainvoke(state, config))
    resumed = asyncio.run(
        compiled.ainvoke(
            Command(resume={"approved": True, "code": "print('reviewed')"}),
            config,
        )
    )
    assert resumed["plan"][0]["args"]["code"] == "print('reviewed')"
