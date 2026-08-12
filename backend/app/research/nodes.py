"""Nodes of the research graph: explore → plan → execute_step → verify → synthesize.

Nodes receive the LangGraph config as second argument; a WebSocket emitter can
be injected via config["configurable"]["emit"] for real-time streaming.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Awaitable, Callable, Optional

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from app.agents.llm import get_llm
from app.config import get_settings
from app.research.state import ResearchState, ResearchStep, StepResult
from app.research.tools import TOOL_SPECS, run_tool, summarize_result, tool_specs_text
from app.services.artifact_service import artifact_store
from app.services.workspace_service import get_existing_workspace
from app.tools.viz_tools import generate_echart_option, recommend_chart_type

Emitter = Callable[[dict[str, Any]], Awaitable[None]]


async def _emit(config: RunnableConfig | None, event: str, data: Any, agent: str | None = None) -> None:
    emit: Emitter | None = ((config or {}).get("configurable") or {}).get("emit")
    if emit is not None:
        await emit({"event": event, "agent": agent, "data": data})


def _clean_llm_json(raw: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL)
    if "```" in text:
        blocks = re.findall(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL)
        if blocks:
            text = blocks[0]
        else:
            text = re.sub(r"```\w*", "", text)
    return text.strip()


def _catalog_text(catalog: dict[str, Any], max_chars: int = 3500) -> str:
    tables = []
    for t in catalog.get("tables", []):
        cols = ", ".join(f'"{c["name"]}"({c["type"]})' for c in t.get("columns", [])[:40])
        tables.append(
            f'表 "{t["table_name"]}"（来源: {t["file_name"]} / {t["source"]}，{t["row_count"]} 行）\n'
            f"  字段: {cols}\n"
            f"  样本: {json.dumps(t.get('sample_rows', [])[:2], ensure_ascii=False, default=str)[:400]}"
        )
    return "\n".join(tables)[:max_chars]


# ---------- explore ----------

async def explore_node(state: ResearchState, config: Optional[RunnableConfig] = None) -> dict:
    """Build the data catalog from the session workspace."""
    workspace = get_existing_workspace(state["session_id"])
    if workspace is None:
        return {"error": "Workspace not initialized for session", "catalog": {"tables": []}}
    catalog = workspace.catalog()
    await _emit(config, "catalog", catalog, agent="Explorer")
    return {"catalog": catalog, "error": None}


# ---------- plan ----------

PLANNER_PROMPT = """\
你是一个数据研究规划器。根据数据目录和用户问题，产出一个 JSON 研究计划。

可用工具:
{tools}

规则:
- 输出 JSON 对象: {{"steps": [{{"id": 1, "goal": "...", "tool": "run_sql", "args": {{...}}, "expects": "..."}}]}}
- 最多 {max_steps} 个步骤；每步一个工具调用
- id 必须是未使用过的整数，从 {next_id} 开始递增
- 先用 run_sql 取数（表名/列名必须严格来自数据目录，SQL 加 LIMIT 500），再用统计/图表工具加工，统计与图表步骤用 input_from 引用前面 run_sql 步骤的 id
- 数据在同一个 DuckDB 连接中，跨表/跨文件 JOIN 直接写在 SQL 里
- 至少为最重要的 1-2 个结果安排 build_chart
- 只有 SQL 和固定统计工具无法完成任务时才使用 run_python_sandbox；代码必须把文件写入 OUTPUT_DIR，
  可从 INPUTS["step_<id>"] 读取引用结果，或从 INPUT_DIR / INPUT_FILES 读取原始文件
- run_python_sandbox 会触发用户审批，不能用它执行网络、Shell、pip 或修改输入文件
- 只输出 JSON，不要 markdown、不要解释
"""


def _fallback_plan(catalog: dict[str, Any], next_id: int) -> list[ResearchStep]:
    steps: list[ResearchStep] = []
    sid = next_id
    for t in catalog.get("tables", [])[:3]:
        steps.append({
            "id": sid,
            "goal": f"预览表 {t['table_name']}",
            "tool": "run_sql",
            "args": {"sql": f'SELECT * FROM "{t["table_name"]}" LIMIT 100'},
            "expects": "获得该表的字段与样本数据",
        })
        sid += 1
    if steps:
        steps.append({
            "id": sid,
            "goal": "对第一张表做描述性统计",
            "tool": "describe",
            "args": {"input_from": steps[0]["id"]},
            "expects": "数值分布概况",
        })
    return steps


def _validate_plan(raw_steps: Any, used_ids: set[int], max_steps: int) -> list[ResearchStep]:
    if not isinstance(raw_steps, list):
        raise ValueError("plan steps must be a list")
    steps: list[ResearchStep] = []
    next_id = (max(used_ids) + 1) if used_ids else 1
    for item in raw_steps[:max_steps]:
        if not isinstance(item, dict):
            continue
        tool = item.get("tool", "")
        if tool not in TOOL_SPECS:
            continue
        args = item.get("args")
        if not isinstance(args, dict):
            continue
        step_id = item.get("id")
        if not isinstance(step_id, int) or step_id in used_ids:
            step_id = next_id
        used_ids.add(step_id)
        next_id = max(next_id, step_id) + 1
        steps.append({
            "id": step_id,
            "goal": str(item.get("goal", ""))[:200],
            "tool": tool,
            "args": args,
            "expects": str(item.get("expects", ""))[:200],
        })
    return steps


async def plan_node(state: ResearchState, config: Optional[RunnableConfig] = None) -> dict:
    """Generate (or regenerate) the structured research plan."""
    settings = get_settings()
    catalog = state.get("catalog") or {"tables": []}
    step_results = state.get("step_results", [])
    replan_count = state.get("replan_count", 0)
    used_ids = {r["id"] for r in step_results}

    remaining_budget = max(settings.max_research_steps - len(step_results), 1)
    next_id = (max(used_ids) + 1) if used_ids else 1

    failure_context = ""
    if step_results:
        lines = []
        for r in step_results:
            mark = "成功" if r.get("status") == "ok" else f"失败: {r.get('error', '')}"
            lines.append(f"- 步骤 {r['id']} [{r['tool']}] {r.get('goal','')} → {mark}；摘要: {r.get('summary','')[:200]}")
        failure_context = (
            "\n\n已执行的步骤（成功步骤的结果可通过 input_from 引用，不要重复执行）:\n" + "\n".join(lines)
        )

    prompt = (
        f"数据目录:\n{_catalog_text(catalog)}\n\n"
        f"用户问题: {state['user_query']}{failure_context}\n\n"
        f"生成研究计划 JSON:"
    )
    system = PLANNER_PROMPT.format(
        tools=tool_specs_text(),
        max_steps=min(remaining_budget, 8),
        next_id=next_id,
    )

    steps: list[ResearchStep] = []
    try:
        llm = get_llm()
        response = await llm.ainvoke([("system", system), ("user", prompt)])
        parsed = json.loads(_clean_llm_json(response.content))
        raw_steps = parsed.get("steps") if isinstance(parsed, dict) else parsed
        steps = _validate_plan(raw_steps, set(used_ids), min(remaining_budget, 8))
    except Exception:
        steps = []

    if not steps:
        steps = _fallback_plan(catalog, next_id)

    await _emit(config, "plan", {
        "steps": [
            {
                "id": s["id"],
                "goal": s["goal"],
                "tool": s["tool"],
                "expects": s.get("expects", ""),
            }
            for s in steps
        ],
        "replan": replan_count > 0,
    }, agent="Planner")

    return {
        "plan": steps,
        "current_index": 0,
        "replan_count": replan_count,
        "error": None,
    }


# ---------- execute ----------

REPAIR_PROMPT = """\
你是一个工具调用修复器。一次工具调用失败了，请根据错误信息修正参数。

工具: {tool}
工具说明: {spec}
原参数: {args}
错误: {error}

数据目录:
{catalog}

只输出修正后的参数 JSON 对象，不要解释。"""


async def execute_node(state: ResearchState, config: Optional[RunnableConfig] = None) -> dict:
    """Execute the current plan step with bounded arg-repair retries."""
    settings = get_settings()
    plan = state.get("plan", [])
    index = state.get("current_index", 0)
    artifacts = dict(state.get("artifacts", {}))
    step_results = list(state.get("step_results", []))

    if index >= len(plan):
        return {"current_index": index}

    step = plan[index]
    step_id = step["id"]
    tool = step["tool"]
    args = dict(step.get("args", {}))
    workspace = get_existing_workspace(state["session_id"])
    state_artifact_key = f"step_{step_id}"
    persistent_artifact_id = f"{state['run_id']}_step_{step_id}"

    await _emit(config, "step_start", {
        "id": step_id, "goal": step.get("goal", ""), "tool": tool,
    }, agent="Executor")
    if tool == "run_sql" and args.get("sql"):
        await _emit(config, "sql_preview", {"sql": f"-- {step.get('goal','')}\n{args['sql']}"}, agent="Executor")

    result: dict[str, Any] | None = None
    error: str | None = None
    retries = 0
    started = time.time()

    while retries <= settings.max_step_retries:
        try:
            result = run_tool(workspace, tool, args, artifacts)
            error = None
            break
        except Exception as exc:
            error = str(exc)
            retries += 1
            if retries > settings.max_step_retries:
                break
            # LLM arg repair with the concrete error message
            try:
                llm = get_llm()
                repair = await llm.ainvoke([(
                    "user",
                    REPAIR_PROMPT.format(
                        tool=tool,
                        spec=json.dumps(TOOL_SPECS.get(tool, {}), ensure_ascii=False),
                        args=json.dumps(args, ensure_ascii=False),
                        error=error,
                        catalog=_catalog_text(state.get("catalog") or {}, max_chars=2000),
                    ),
                )])
                fixed = json.loads(_clean_llm_json(repair.content))
                if isinstance(fixed, dict) and fixed:
                    args = fixed
            except Exception:
                break

    elapsed_ms = int((time.time() - started) * 1000)

    step_result: StepResult = {
        "id": step_id,
        "goal": step.get("goal", ""),
        "tool": tool,
        "args": args,
        "status": "ok" if error is None else "failed",
        "summary": summarize_result(tool, result) if result is not None else "",
        "error": error,
        "retries": retries,
        "artifact_id": persistent_artifact_id if error is None else None,
        "state_artifact_key": state_artifact_key if error is None else None,
    }
    step_results.append(step_result)

    if result is not None:
        artifacts[state_artifact_key] = result
        record = artifact_store.save_json(
            state["session_id"],
            persistent_artifact_id,
            result,
            name=f"步骤 {step_id} · {step.get('goal', tool)}",
            kind="tool_result",
            step_id=step_id,
            tool=tool,
        )
        await _emit(
            config,
            "artifact",
            {
                **record.__dict__,
                "download_url": (
                    f"/api/sessions/{state['session_id']}/artifacts/"
                    f"{record.artifact_id}/download"
                ),
            },
            agent="Executor",
        )

        if tool == "run_python_sandbox":
            for position, item in enumerate(result.get("artifacts", []), start=1):
                generated_id = f"{state['run_id']}_step_{step_id}_file_{position}"
                generated = artifact_store.register_existing(
                    state["session_id"],
                    generated_id,
                    item["relative_path"],
                    name=item["name"],
                    media_type=item.get("media_type"),
                    step_id=step_id,
                    tool=tool,
                )
                await _emit(
                    config,
                    "artifact",
                    {
                        **generated.__dict__,
                        "download_url": (
                            f"/api/sessions/{state['session_id']}/artifacts/"
                            f"{generated.artifact_id}/download"
                        ),
                    },
                    agent="Executor",
                )
        if tool == "run_sql":
            await _emit(config, "query_results", {
                "columns": result.get("columns", []),
                "data": result.get("data", [])[:20],
                "row_count": result.get("row_count", 0),
                "label": step.get("goal", ""),
            }, agent="Executor")
        if tool == "build_chart" and result.get("chart_spec"):
            await _emit(config, "chart", result["chart_spec"], agent="Executor")

    await _emit(config, "step_end", {
        "id": step_id,
        "status": step_result["status"],
        "summary": step_result["summary"][:300],
        "error": error,
        "retries": retries,
        "elapsed_ms": elapsed_ms,
    }, agent="Executor")

    return {
        "step_results": step_results,
        "artifacts": artifacts,
        "current_index": index + 1,
    }


# ---------- verify ----------

def _current_step(state: ResearchState) -> ResearchStep | None:
    plan = state.get("plan", [])
    index = state.get("current_index", 0)
    return plan[index] if index < len(plan) else None


def _needs_review(state: ResearchState) -> bool:
    step = _current_step(state)
    return bool(step and step.get("tool") == "run_python_sandbox")


def route_after_plan(state: ResearchState) -> str:
    if not state.get("plan"):
        return "synthesize"
    return "review" if _needs_review(state) else "execute"


async def human_review_node(
    state: ResearchState,
    config: Optional[RunnableConfig] = None,
) -> dict:
    """Pause before generated Python executes and resume with the user's decision."""
    step = _current_step(state)
    if step is None:
        return {"approval_decision": {"approved": False}}

    request = {
        "type": "python_execution",
        "step_id": step["id"],
        "goal": step.get("goal", ""),
        "tool": step.get("tool", ""),
        "code": step.get("args", {}).get("code", ""),
        "timeout_seconds": step.get("args", {}).get(
            "timeout_seconds",
            get_settings().sandbox_timeout_seconds,
        ),
        "input_from": step.get("args", {}).get("input_from"),
        "message": "隔离 Python 分析即将执行，请检查代码和输入后批准或拒绝。",
    }
    await _emit(config, "approval_required", request, agent="HumanReview")
    decision = interrupt(request)
    if not isinstance(decision, dict):
        decision = {"approved": bool(decision)}

    approved = bool(decision.get("approved"))
    if approved and isinstance(decision.get("code"), str):
        plan = list(state.get("plan", []))
        index = state.get("current_index", 0)
        updated = dict(plan[index])
        updated_args = dict(updated.get("args", {}))
        updated_args["code"] = decision["code"][:50_000]
        updated["args"] = updated_args
        plan[index] = updated
    else:
        plan = state.get("plan", [])

    await _emit(
        config,
        "approval_resolved",
        {"step_id": step["id"], "approved": approved},
        agent="HumanReview",
    )
    return {"approval_decision": decision, "plan": plan}


def route_after_review(state: ResearchState) -> str:
    decision = state.get("approval_decision") or {}
    return "execute" if decision.get("approved") else "reject"


async def reject_step_node(
    state: ResearchState,
    config: Optional[RunnableConfig] = None,
) -> dict:
    """Record a user-rejected Python step without executing it."""
    step = _current_step(state)
    if step is None:
        return {}
    results = list(state.get("step_results", []))
    result: StepResult = {
        "id": step["id"],
        "goal": step.get("goal", ""),
        "tool": step.get("tool", ""),
        "args": {},
        "status": "skipped",
        "summary": "用户拒绝执行该 Python 步骤。",
        "error": None,
        "retries": 0,
        "artifact_id": None,
        "state_artifact_key": None,
    }
    results.append(result)
    await _emit(
        config,
        "step_end",
        {
            "id": step["id"],
            "status": "skipped",
            "summary": result["summary"],
            "error": None,
            "retries": 0,
            "elapsed_ms": 0,
        },
        agent="HumanReview",
    )
    return {
        "step_results": results,
        "current_index": state.get("current_index", 0) + 1,
        "approval_decision": None,
    }


async def verify_node(state: ResearchState, config: Optional[RunnableConfig] = None) -> dict:
    """Deterministic verification: decide next / replan / synthesize."""
    settings = get_settings()
    plan = state.get("plan", [])
    index = state.get("current_index", 0)
    step_results = state.get("step_results", [])
    replan_count = state.get("replan_count", 0)

    last = step_results[-1] if step_results else None

    # Hard budget: total executed steps
    if len(step_results) >= settings.max_research_steps:
        return {"route": "synthesize"}

    # A failed data-foundation step (run_sql) triggers replanning while budget allows
    if (
        last is not None
        and last.get("status") == "failed"
        and last.get("tool") == "run_sql"
        and replan_count < settings.max_replans
    ):
        await _emit(config, "replan", {
            "reason": last.get("error", ""), "failed_step": last.get("id"),
        }, agent="Verifier")
        return {"route": "replan", "replan_count": replan_count + 1}

    if index < len(plan):
        return {"route": "next"}
    return {"route": "synthesize"}


def route_after_verify(state: ResearchState) -> str:
    route = state.get("route", "synthesize")
    if route == "next" and _needs_review(state):
        return "review"
    return route


# ---------- synthesize ----------

REPORT_PROMPT = """\
你是一位严谨的资深数据分析师。请直接回答用户的问题，并撰写一份适合业务阅读的中文分析报告。

严格使用以下 Markdown 结构：

## 分析结论
用 2-4 句话回答用户问题，先说最重要的差异或规律，再说明证据。随后用一行引用块突出核心结论：
> **核心结论：** ...

## 核心指标
用一个紧凑的 Markdown 表格列出 3-6 个最能回答问题的指标；必须包含清晰的分组、单位、样本量或差值（数据允许时）。

## 详细分析
只保留与用户问题直接相关的 2-4 个子章节。每个子章节使用 `###` 标题，先给数字，再解释含义，并标注证据编号（如「证据 3」对应步骤 3 的结果）。

## 数据质量与限制
明确列出缺失值、记录口径、样本不均衡、潜在偏差以及不能从现有数据推出的结论。如果存在重要口径问题，使用：
> **数据口径提醒：** ...

## 建议
只给出 2-4 条能由当前数据直接支持的后续分析或数据治理建议。

写作与统计要求：
- 只使用输入中明确提供的数字，禁止补造统计量、P 值、因果关系或业务背景。
- 只有输入包含统计检验结果（如 Welch t 检验）时，才能使用“显著”或报告 P 值；否则使用“观察到差异”。
- 区分“数据记录为 0”和“真实行为为 0”。遇到系统性零值或缺失时优先提示记录偏差。
- 不把相关性写成因果；百分比、倍数和差值必须能由输入数据核验。
- 避免重复同一数字；全文以 700-1200 个汉字为宜。
- 表格前后必须留空行；不复述 SQL，不输出思考过程或无关套话。
"""


def _auto_charts(artifacts: dict[str, dict], step_results: list[StepResult]) -> list[dict]:
    """Generate charts for successful run_sql artifacts when the plan produced none."""
    charts: list[dict] = []
    for r in step_results:
        if len(charts) >= 3:
            break
        if r.get("status") != "ok" or r.get("tool") != "run_sql":
            continue
        artifact = artifacts.get(r.get("state_artifact_key") or "")
        if not artifact or len(artifact.get("data", [])) < 2:
            continue
        data_json = json.dumps(artifact, ensure_ascii=False, default=str)
        try:
            recs = json.loads(recommend_chart_type.invoke({
                "data_json": data_json, "analysis_context": r.get("goal", ""),
            }))
            if not recs:
                continue
            rec = recs[0]
            x = rec.get("x") or rec.get("category")
            y = rec.get("y") or rec.get("value")
            if not x or not y:
                continue
            spec = json.loads(generate_echart_option.invoke({
                "data_json": data_json,
                "chart_type": rec.get("type", "bar"),
                "x_field": x,
                "y_field": y,
                "title": r.get("goal", ""),
            }))
            if "series" in spec:
                charts.append(spec)
        except Exception:
            continue
    return charts


async def synthesize_node(state: ResearchState, config: Optional[RunnableConfig] = None) -> dict:
    """Bind evidence to artifacts, ensure charts exist, and write the report."""
    artifacts = state.get("artifacts", {})
    step_results = state.get("step_results", [])
    user_query = state.get("user_query", "")

    evidence = [
        {
            "step_id": r["id"],
            "tool": r["tool"],
            "goal": r.get("goal", ""),
            "artifact_id": r.get("artifact_id"),
            "summary": r.get("summary", ""),
        }
        for r in step_results
        if r.get("status") == "ok"
    ]

    chart_specs = [
        artifacts[r["state_artifact_key"]]["chart_spec"]
        for r in step_results
        if r.get("status") == "ok"
        and r.get("tool") == "build_chart"
        and r.get("state_artifact_key")
        and "chart_spec" in artifacts.get(r["state_artifact_key"], {})
    ]
    if not chart_specs:
        chart_specs = _auto_charts(artifacts, step_results)
        for spec in chart_specs:
            await _emit(config, "chart", spec, agent="Synthesizer")

    # Evidence sections with real numbers for the report LLM
    sections = []
    for ev in evidence:
        result = next(
            (r for r in step_results if r.get("id") == ev["step_id"]),
            {},
        )
        artifact = artifacts.get(result.get("state_artifact_key") or "", {})
        if ev["tool"] == "run_sql":
            body = (
                f"字段: {artifact.get('columns', [])}\n"
                f"行数: {artifact.get('row_count', 0)}\n"
                f"数据预览: {json.dumps(artifact.get('data', [])[:12], ensure_ascii=False, default=str)[:1400]}"
            )
        elif ev["tool"] == "build_chart":
            continue
        else:
            body = json.dumps(artifact, ensure_ascii=False, default=str)[:1400]
        sections.append(f"### 证据 {ev['step_id']}：{ev['goal']}（工具: {ev['tool']}）\n{body}")

    failures = [
        f"- 步骤 {r['id']}（{r.get('goal','')}）失败: {r.get('error','')}"
        for r in step_results if r.get("status") == "failed"
    ]
    failure_text = ("\n\n执行中失败的步骤（报告需说明相应限制）:\n" + "\n".join(failures)) if failures else ""

    chart_titles = [
        s.get("title", {}).get("text", "") for s in chart_specs
        if isinstance(s.get("title"), dict)
    ]

    prompt = (
        f"用户问题: {user_query}\n\n"
        f"研究证据（报告数字的唯一事实来源，引用时标注证据编号）:\n\n"
        + "\n\n".join(sections)[:8000]
        + failure_text
        + f"\n\n已生成图表: {', '.join(t for t in chart_titles if t) or '无'}\n\n"
        "请严格按指定结构撰写报告。若关键数据不足，请明确说明，不要猜测。"
    )

    try:
        llm = get_llm(temperature=0.3)
        response = await llm.ainvoke([("system", REPORT_PROMPT), ("user", prompt)])
        report = re.sub(r"<think>.*?</think>", "", response.content, flags=re.DOTALL).strip()
    except Exception as exc:
        report = f"## 分析结论\n\n报告生成失败：{exc}\n\n以下是各步骤的原始证据摘要：\n\n" + "\n".join(
            f"- 证据 {ev['step_id']}：{ev['summary'][:200]}" for ev in evidence
        )

    await _emit(config, "report", {"markdown": report}, agent="Synthesizer")
    await _emit(config, "evidence", {"items": evidence}, agent="Synthesizer")

    return {
        "evidence": evidence,
        "chart_specs": chart_specs,
        "report": report,
    }
