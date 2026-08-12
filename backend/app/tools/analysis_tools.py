"""Statistical analysis tools powered by pandas/numpy."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd
from langchain_core.tools import tool


def _df_from_query_results(query_results: dict[str, Any]) -> pd.DataFrame:
    return pd.DataFrame(query_results["data"], columns=query_results["columns"])


@tool
def descriptive_stats(data_json: str) -> str:
    """Compute descriptive statistics for query result data.

    Args:
        data_json: JSON string of query results with 'columns' and 'data' keys.
    """
    payload = json.loads(data_json)
    df = _df_from_query_results(payload)
    desc = df.describe(include="all").fillna("N/A")
    return json.dumps(
        json.loads(desc.to_json(date_format="iso")),
        ensure_ascii=False,
        default=str,
    )


@tool
def trend_analysis(data_json: str, time_column: str, value_column: str) -> str:
    """Detect trends in time-series data using linear regression.

    Args:
        data_json: JSON string of query results.
        time_column: Column name representing time/order.
        value_column: Column name representing the metric.
    """
    payload = json.loads(data_json)
    df = _df_from_query_results(payload)

    df = df.sort_values(time_column).reset_index(drop=True)
    y = pd.to_numeric(df[value_column], errors="coerce").dropna()
    x = np.arange(len(y))

    if len(y) < 2:
        return json.dumps({"error": "Not enough data points for trend analysis"})

    coeffs = np.polyfit(x, y.values, 1)
    slope, intercept = coeffs

    direction = "increasing" if slope > 0 else "decreasing" if slope < 0 else "flat"

    correlation = np.corrcoef(x, y.values)[0, 1] if len(y) > 2 else 0.0

    pct_change = ((y.values[-1] - y.values[0]) / y.values[0] * 100) if y.values[0] != 0 else 0

    return json.dumps(
        {
            "direction": direction,
            "slope": round(float(slope), 4),
            "r_squared": round(float(correlation**2), 4),
            "start_value": float(y.values[0]),
            "end_value": float(y.values[-1]),
            "pct_change": round(float(pct_change), 2),
            "data_points": len(y),
        },
        ensure_ascii=False,
    )


@tool
def correlation_analysis(data_json: str, columns: str) -> str:
    """Compute pairwise correlation between specified numeric columns.

    Args:
        data_json: JSON string of query results.
        columns: Comma-separated column names to correlate.
    """
    payload = json.loads(data_json)
    df = _df_from_query_results(payload)
    cols = [c.strip() for c in columns.split(",")]
    numeric_df = df[cols].apply(pd.to_numeric, errors="coerce").dropna()

    if numeric_df.empty:
        return json.dumps({"error": "No numeric data available for correlation"})

    corr = numeric_df.corr()
    return json.dumps(
        json.loads(corr.to_json(date_format="iso")),
        ensure_ascii=False,
        default=str,
    )


@tool
def anomaly_detection(data_json: str, value_column: str, threshold: float = 2.0) -> str:
    """Detect anomalies using Z-score method.

    Args:
        data_json: JSON string of query results.
        value_column: Column to check for anomalies.
        threshold: Z-score threshold (default 2.0 = ~95% confidence).
    """
    payload = json.loads(data_json)
    df = _df_from_query_results(payload)
    values = pd.to_numeric(df[value_column], errors="coerce").dropna()

    if len(values) < 3:
        return json.dumps({"error": "Need at least 3 data points"})

    mean = values.mean()
    std = values.std()

    if std == 0:
        return json.dumps({"anomalies": [], "message": "No variance in data"})

    z_scores = (values - mean) / std
    anomaly_mask = z_scores.abs() > threshold
    anomaly_indices = values[anomaly_mask].index.tolist()

    anomalies = []
    for idx in anomaly_indices:
        anomalies.append({
            "index": int(idx),
            "value": float(values[idx]),
            "z_score": round(float(z_scores[idx]), 3),
        })

    return json.dumps(
        {
            "total_points": len(values),
            "anomaly_count": len(anomalies),
            "mean": round(float(mean), 4),
            "std": round(float(std), 4),
            "threshold": threshold,
            "anomalies": anomalies,
        },
        ensure_ascii=False,
    )
