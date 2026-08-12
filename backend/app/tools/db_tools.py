"""DuckDB tools for schema inspection and SQL execution."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from langchain_core.tools import tool

from app.services.excel_service import get_excel_load_config, load_excel_dataframe


def _sanitize_table_name(raw: str) -> str:
    """Ensure the table name is a valid DuckDB identifier."""
    name = re.sub(r"[^\w]+", "_", raw, flags=re.UNICODE).strip("_").lower()
    if not name:
        name = "data"
    if name[0:1].isdigit():
        name = f"t_{name}"
    return name


def _get_connection(file_path: str) -> duckdb.DuckDBPyConnection:
    """Create a DuckDB connection and register the CSV/Parquet file as a table."""
    conn = duckdb.connect(database=":memory:")
    p = Path(file_path)
    table_name = _sanitize_table_name(p.stem)

    if p.suffix.lower() == ".csv":
        conn.execute(
            f'CREATE TABLE "{table_name}" AS SELECT * FROM read_csv_auto(\'{file_path}\')'
        )
    elif p.suffix.lower() in (".parquet", ".pq"):
        conn.execute(
            f'CREATE TABLE "{table_name}" AS SELECT * FROM read_parquet(\'{file_path}\')'
        )
    elif p.suffix.lower() in (".xlsx", ".xls"):
        if p.suffix.lower() == ".xls":
            raise ValueError(
                "Legacy .xls files are not supported by the multi-sheet loader yet. "
                "Please save the workbook as .xlsx."
            )
        config = get_excel_load_config(file_path)
        table_name = _sanitize_table_name(config.sheet_name)
        df = load_excel_dataframe(file_path)
        conn.register("__tmp_df", df)
        conn.execute(f'CREATE TABLE "{table_name}" AS SELECT * FROM __tmp_df')
    else:
        raise ValueError(f"Unsupported file format: {p.suffix}")

    return conn, table_name


_CONN_CACHE: dict[str, tuple[duckdb.DuckDBPyConnection, str]] = {}


def get_or_create_connection(file_path: str) -> tuple[duckdb.DuckDBPyConnection, str]:
    if file_path not in _CONN_CACHE:
        _CONN_CACHE[file_path] = _get_connection(file_path)
    return _CONN_CACHE[file_path]


def clear_connection_cache(file_path: str | None = None) -> None:
    if file_path is None:
        for conn, _ in _CONN_CACHE.values():
            conn.close()
        _CONN_CACHE.clear()
        return

    cached = _CONN_CACHE.pop(file_path, None)
    if cached is not None:
        cached[0].close()


@tool
def inspect_schema(file_path: str) -> str:
    """Inspect the schema of a data file. Returns column names, types, and sample values.

    Args:
        file_path: Path to the data file (CSV, Parquet, or Excel).
    """
    conn, table_name = get_or_create_connection(file_path)

    columns_info = conn.execute(
        f"SELECT column_name, data_type FROM information_schema.columns "
        f"WHERE table_name = '{table_name}'"
    ).fetchall()

    row_count = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]

    sample = conn.execute(f'SELECT * FROM "{table_name}" LIMIT 5').fetchdf()

    schema = {
        "table_name": table_name,
        "row_count": row_count,
        "columns": [
            {"name": col, "type": dtype} for col, dtype in columns_info
        ],
        "sample_rows": json.loads(
            sample.to_json(orient="records", date_format="iso")
        ),
    }
    return json.dumps(schema, ensure_ascii=False, default=str)


@tool
def execute_sql(file_path: str, sql: str) -> str:
    """Execute a SQL query against the loaded data and return results.

    Args:
        file_path: Path to the data file.
        sql: The SQL query to execute.
    """
    conn, table_name = get_or_create_connection(file_path)

    forbidden = ["DROP", "DELETE", "UPDATE", "INSERT", "ALTER", "TRUNCATE"]
    sql_upper = sql.upper().strip()
    for kw in forbidden:
        pattern = rf'\b{kw}\b'
        if __import__("re").search(pattern, sql_upper):
            return json.dumps({"error": f"Forbidden SQL keyword: {kw}"})

    try:
        result_df = conn.execute(sql).fetchdf()

        if len(result_df) > 500:
            result_df = result_df.head(500)
            truncated = True
        else:
            truncated = False

        return json.dumps(
            {
                "columns": list(result_df.columns),
                "data": json.loads(
                    result_df.to_json(orient="records", date_format="iso")
                ),
                "row_count": len(result_df),
                "truncated": truncated,
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as e:
        return json.dumps({"error": str(e)})


@tool
def get_column_stats(file_path: str, column_name: str) -> str:
    """Get descriptive statistics for a specific column.

    Args:
        file_path: Path to the data file.
        column_name: Name of the column to analyze.
    """
    conn, table_name = get_or_create_connection(file_path)

    try:
        stats = conn.execute(
            f"""
            SELECT
                COUNT({column_name}) as count,
                COUNT(DISTINCT {column_name}) as unique_count,
                MIN({column_name}) as min_val,
                MAX({column_name}) as max_val,
                AVG(TRY_CAST({column_name} AS DOUBLE)) as avg_val,
                MEDIAN(TRY_CAST({column_name} AS DOUBLE)) as median_val,
                STDDEV(TRY_CAST({column_name} AS DOUBLE)) as stddev_val
            FROM "{table_name}"
            """
        ).fetchdf()
        return json.dumps(
            json.loads(stats.to_json(orient="records", date_format="iso"))[0],
            ensure_ascii=False,
            default=str,
        )
    except Exception as e:
        return json.dumps({"error": str(e)})
