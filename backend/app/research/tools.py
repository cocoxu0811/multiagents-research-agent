"""Tool layer for the research agent.

Every tool takes structured args, reads inputs either from the session
workspace (run_sql) or from a previous step's artifact (input_from), and
returns a JSON-serializable result dict. Raises ValueError on bad input.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from app.services.workspace_service import Workspace
from app.services.sandbox_service import run_python

try:
    from scipy import stats as _scipy_stats
except ImportError:  # pragma: no cover
    _scipy_stats = None


TOOL_SPECS: dict[str, dict[str, Any]] = {
    "run_sql": {
        "description": "对工作区中的表执行只读 DuckDB SQL（可跨文件 JOIN）。表名必须来自 catalog。",
        "args": {"sql": "DuckDB SELECT 语句，必须带 LIMIT"},
    },
    "describe": {
        "description": "对前一步 run_sql 的结果做描述性统计。",
        "args": {"input_from": "前序 run_sql 步骤的 id（整数）"},
    },
    "correlation": {
        "description": "计算前序结果中数值列的两两相关系数。",
        "args": {"input_from": "前序步骤 id", "columns": "逗号分隔的数值列名"},
    },
    "group_compare": {
        "description": "按分组列比较数值列（组内 n/均值/标准差；恰好两组时做 Welch t 检验）。",
        "args": {"input_from": "前序步骤 id", "group_column": "分组列名", "value_column": "数值列名"},
    },
    "trend": {
        "description": "对时间序列做线性趋势分析（斜率、R²、变化百分比）。",
        "args": {"input_from": "前序步骤 id", "time_column": "时间/顺序列", "value_column": "数值列"},
    },
    "anomaly": {
        "description": "用 Z-score 检测数值列中的异常值。",
        "args": {"input_from": "前序步骤 id", "value_column": "数值列", "threshold": "Z 阈值，默认 2.0"},
    },
    "build_chart": {
        "description": "根据前序结果生成 ECharts 图表。",
        "args": {
            "input_from": "前序步骤 id",
            "chart_type": "bar | line | pie | scatter",
            "x_field": "X 轴/类别字段",
            "y_field": "Y 轴/数值字段",
            "title": "图表标题（中文）",
        },
    },
    "run_python_sandbox": {
        "description": (
            "在隔离容器中执行受控 Python 分析。仅在 SQL/固定统计工具无法完成时使用；"
            "执行前必须由用户审批。代码可读取 INPUT_FILES（只读上传文件）、INPUTS"
            "（input_from 引用的结构化结果），产物必须写入 OUTPUT_DIR。"
        ),
        "args": {
            "code": "Python 代码；禁止网络、Shell、pip 和危险模块",
            "input_from": "可选：前序步骤 id 或 id 数组",
            "timeout_seconds": "可选，最长不超过系统配置",
        },
    },
}


def tool_specs_text() -> str:
    lines = []
    for name, spec in TOOL_SPECS.items():
        args = ", ".join(f"{k}: {v}" for k, v in spec["args"].items())
        lines.append(f"- {name}: {spec['description']} 参数: {{{args}}}")
    return "\n".join(lines)


def _resolve_input(args: dict[str, Any], artifacts: dict[str, dict[str, Any]]) -> pd.DataFrame:
    step_id = args.get("input_from")
    if step_id is None:
        raise ValueError("Missing required arg 'input_from'")
    artifact = artifacts.get(f"step_{step_id}")
    if artifact is None:
        raise ValueError(f"No artifact found for step {step_id}")
    data = artifact.get("data")
    columns = artifact.get("columns")
    if not data:
        raise ValueError(f"Artifact of step {step_id} contains no rows")
    return pd.DataFrame(data, columns=columns)


def _require_column(df: pd.DataFrame, name: str) -> None:
    if name not in df.columns:
        raise ValueError(f"Column '{name}' not found; available: {list(df.columns)}")


# ---------- tool implementations ----------

def _tool_run_sql(workspace: Workspace, args: dict[str, Any], artifacts: dict) -> dict[str, Any]:
    sql = args.get("sql", "")
    if not sql.strip():
        raise ValueError("Missing required arg 'sql'")
    return workspace.run_sql(sql)


def _tool_describe(workspace: Workspace, args: dict, artifacts: dict) -> dict[str, Any]:
    df = _resolve_input(args, artifacts)
    desc = df.describe(include="all").fillna("N/A")
    return {"describe": desc.to_dict(), "row_count": len(df)}


def _tool_correlation(workspace: Workspace, args: dict, artifacts: dict) -> dict[str, Any]:
    df = _resolve_input(args, artifacts)
    cols = [c.strip() for c in str(args.get("columns", "")).split(",") if c.strip()]
    if len(cols) < 2:
        raise ValueError("'columns' must list at least two column names")
    for c in cols:
        _require_column(df, c)
    numeric = df[cols].apply(pd.to_numeric, errors="coerce").dropna()
    if len(numeric) < 3:
        raise ValueError("Not enough numeric rows for correlation")
    return {"correlation": numeric.corr().round(4).to_dict(), "sample_size": len(numeric)}


def _tool_group_compare(workspace: Workspace, args: dict, artifacts: dict) -> dict[str, Any]:
    df = _resolve_input(args, artifacts)
    group_col = args.get("group_column", "")
    value_col = args.get("value_column", "")
    _require_column(df, group_col)
    _require_column(df, value_col)

    df = df[[group_col, value_col]].copy()
    df[value_col] = pd.to_numeric(df[value_col], errors="coerce")
    df = df.dropna()
    if df.empty:
        raise ValueError("No numeric data after cleaning")

    groups = []
    for name, sub in df.groupby(group_col):
        vals = sub[value_col]
        groups.append({
            "group": str(name),
            "n": int(len(vals)),
            "mean": round(float(vals.mean()), 4),
            "std": round(float(vals.std(ddof=1)), 4) if len(vals) > 1 else 0.0,
        })
    groups.sort(key=lambda g: g["n"], reverse=True)

    result: dict[str, Any] = {"groups": groups, "value_column": value_col, "group_column": group_col}

    if len(groups) == 2 and all(g["n"] >= 3 for g in groups):
        a = df[df[group_col].astype(str) == groups[0]["group"]][value_col].to_numpy(dtype=float)
        b = df[df[group_col].astype(str) == groups[1]["group"]][value_col].to_numpy(dtype=float)
        if _scipy_stats is not None:
            t_stat, p_value = _scipy_stats.ttest_ind(a, b, equal_var=False)
            result["welch_t_test"] = {
                "t_statistic": round(float(t_stat), 4),
                "p_value": round(float(p_value), 6),
                "method": "Welch t-test (scipy)",
            }
        else:
            # Normal approximation for large samples when scipy is unavailable
            se = math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
            if se > 0:
                z = (a.mean() - b.mean()) / se
                p = 2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2))))
                result["welch_t_test"] = {
                    "t_statistic": round(float(z), 4),
                    "p_value": round(float(p), 6),
                    "method": "normal approximation (scipy unavailable)",
                }
    return result


def _tool_trend(workspace: Workspace, args: dict, artifacts: dict) -> dict[str, Any]:
    df = _resolve_input(args, artifacts)
    time_col = args.get("time_column", "")
    value_col = args.get("value_column", "")
    _require_column(df, time_col)
    _require_column(df, value_col)

    df = df.sort_values(time_col).reset_index(drop=True)
    y = pd.to_numeric(df[value_col], errors="coerce").dropna()
    if len(y) < 3:
        raise ValueError("Not enough data points for trend analysis")
    x = np.arange(len(y))
    slope, _ = np.polyfit(x, y.to_numpy(), 1)
    corr = np.corrcoef(x, y.to_numpy())[0, 1]
    first, last = float(y.iloc[0]), float(y.iloc[-1])
    return {
        "direction": "increasing" if slope > 0 else "decreasing" if slope < 0 else "flat",
        "slope": round(float(slope), 4),
        "r_squared": round(float(corr ** 2), 4),
        "start_value": first,
        "end_value": last,
        "pct_change": round((last - first) / first * 100, 2) if first != 0 else None,
        "data_points": int(len(y)),
    }


def _tool_anomaly(workspace: Workspace, args: dict, artifacts: dict) -> dict[str, Any]:
    df = _resolve_input(args, artifacts)
    value_col = args.get("value_column", "")
    _require_column(df, value_col)
    threshold = float(args.get("threshold", 2.0))

    values = pd.to_numeric(df[value_col], errors="coerce").dropna()
    if len(values) < 3:
        raise ValueError("Need at least 3 data points")
    mean, std = values.mean(), values.std(ddof=1)
    if std == 0:
        return {"anomaly_count": 0, "message": "No variance in data"}
    z = (values - mean) / std
    mask = z.abs() > threshold
    anomalies = [
        {"index": int(i), "value": float(values[i]), "z_score": round(float(z[i]), 3)}
        for i in values[mask].index[:20]
    ]
    return {
        "total_points": int(len(values)),
        "anomaly_count": int(mask.sum()),
        "mean": round(float(mean), 4),
        "std": round(float(std), 4),
        "threshold": threshold,
        "anomalies": anomalies,
    }


def _tool_build_chart(workspace: Workspace, args: dict, artifacts: dict) -> dict[str, Any]:
    df = _resolve_input(args, artifacts)
    chart_type = args.get("chart_type", "bar")
    x_field = args.get("x_field", "")
    y_field = args.get("y_field", "")
    title = args.get("title", "")
    _require_column(df, x_field)
    _require_column(df, y_field)

    x_values = df[x_field].tolist()
    y_values = pd.to_numeric(df[y_field], errors="coerce").fillna(0).tolist()

    option: dict[str, Any] = {
        "title": {"text": title, "left": "center"},
        "tooltip": {"trigger": "axis" if chart_type != "pie" else "item"},
        "grid": {"left": "3%", "right": "4%", "bottom": "3%", "containLabel": True},
    }
    if chart_type == "bar":
        option["xAxis"] = {"type": "category", "data": [str(v) for v in x_values]}
        option["yAxis"] = {"type": "value"}
        option["series"] = [{"type": "bar", "data": y_values, "itemStyle": {"borderRadius": [4, 4, 0, 0]}}]
    elif chart_type == "line":
        option["xAxis"] = {"type": "category", "data": [str(v) for v in x_values]}
        option["yAxis"] = {"type": "value"}
        option["series"] = [{"type": "line", "data": y_values, "smooth": True, "areaStyle": {"opacity": 0.15}}]
    elif chart_type == "pie":
        option["series"] = [{
            "type": "pie",
            "radius": ["40%", "70%"],
            "data": [{"name": str(x), "value": y} for x, y in zip(x_values, y_values)],
        }]
        option["legend"] = {"orient": "vertical", "left": "left"}
        option.pop("grid", None)
    elif chart_type == "scatter":
        option["xAxis"] = {"type": "value", "name": x_field}
        option["yAxis"] = {"type": "value", "name": y_field}
        option["series"] = [{"type": "scatter", "data": list(zip(x_values, y_values)), "symbolSize": 8}]
    else:
        raise ValueError(f"Unsupported chart type: {chart_type}")

    return {"chart_spec": option}


def _tool_run_python_sandbox(
    workspace: Workspace,
    args: dict,
    artifacts: dict,
) -> dict[str, Any]:
    return run_python(workspace, args, artifacts)


_TOOL_IMPLS = {
    "run_sql": _tool_run_sql,
    "describe": _tool_describe,
    "correlation": _tool_correlation,
    "group_compare": _tool_group_compare,
    "trend": _tool_trend,
    "anomaly": _tool_anomaly,
    "build_chart": _tool_build_chart,
    "run_python_sandbox": _tool_run_python_sandbox,
}


def run_tool(
    workspace: Workspace,
    tool_name: str,
    args: dict[str, Any],
    artifacts: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Dispatch a tool call. Raises ValueError / TimeoutError on failure."""
    impl = _TOOL_IMPLS.get(tool_name)
    if impl is None:
        raise ValueError(f"Unknown tool '{tool_name}'. Available: {list(_TOOL_IMPLS)}")
    return impl(workspace, args, artifacts)


def summarize_result(tool_name: str, result: dict[str, Any]) -> str:
    """Compact, LLM-friendly summary of a tool result (context slimming)."""
    if tool_name == "run_sql":
        cols = result.get("columns", [])
        rows = result.get("row_count", 0)
        preview = str(result.get("data", [])[:5])[:600]
        return f"返回 {rows} 行，字段 {cols}。前 5 行: {preview}"
    if tool_name == "build_chart":
        title = result.get("chart_spec", {}).get("title", {}).get("text", "")
        return f"生成图表「{title}」"
    if tool_name == "run_python_sandbox":
        names = [item.get("name", "") for item in result.get("artifacts", [])]
        stdout = str(result.get("stdout", "")).strip()
        return (
            f"沙箱执行完成，耗时 {result.get('duration_ms', 0)} ms，"
            f"产物 {names or '无'}。输出: {stdout[:500]}"
        )
    text = str(result)
    return text[:800]
