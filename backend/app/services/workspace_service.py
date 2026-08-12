"""Session-scoped DuckDB workspace.

All files of a session are registered as tables inside ONE DuckDB connection,
so cross-file JOINs work. The connection is hardened after loading:
external access is disabled and the configuration is locked, and every query
goes through a statement whitelist with timeout and row-limit enforcement.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from app.config import get_settings
from app.services.excel_service import get_excel_load_config, load_excel_dataframe


# ---------- SQL guard ----------

_ALLOWED_LEADING_KEYWORDS = {
    "select",
    "with",
    "describe",
    "summarize",
    "show",
    "explain",
    "from",  # DuckDB FROM-first syntax
}


class SQLGuardError(ValueError):
    """Raised when a query is rejected by the SQL guard."""


def validate_sql(sql: str) -> str:
    """Validate that the query is a single read-only statement.

    Returns the cleaned SQL. Raises SQLGuardError otherwise.
    """
    # Strip comments so keywords hidden behind them are still checked
    cleaned = re.sub(r"--[^\n]*", " ", sql)
    cleaned = re.sub(r"/\*.*?\*/", " ", cleaned, flags=re.DOTALL)
    cleaned = cleaned.strip().rstrip(";").strip()

    if not cleaned:
        raise SQLGuardError("Empty SQL statement")
    if ";" in cleaned:
        raise SQLGuardError("Multiple SQL statements are not allowed")

    leading = cleaned.lstrip("( \n\t")
    first_word = leading.split(None, 1)[0].lower() if leading.split() else ""
    if first_word not in _ALLOWED_LEADING_KEYWORDS:
        raise SQLGuardError(
            f"Statement type '{first_word.upper()}' is not allowed; only read-only queries are permitted"
        )
    return cleaned


# ---------- Table loading ----------

def _sanitize_table_name(raw: str) -> str:
    name = re.sub(r"[^\w]+", "_", raw, flags=re.UNICODE).strip("_").lower()
    if not name:
        name = "data"
    if name[0:1].isdigit():
        name = f"t_{name}"
    return name


@dataclass
class TableInfo:
    table_name: str
    file_id: str
    file_name: str
    source: str  # sheet name for Excel, file stem otherwise
    row_count: int = 0
    columns: list[dict[str, str]] = field(default_factory=list)
    sample_rows: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class WorkspaceFile:
    file_id: str
    file_path: str
    file_name: str


class Workspace:
    """One DuckDB connection per session holding every uploaded file as a table."""

    def __init__(self, session_id: str, files: list[WorkspaceFile]):
        self.session_id = session_id
        self.files = files
        self._lock = threading.Lock()
        self.conn = duckdb.connect(database=":memory:")
        self.tables: list[TableInfo] = []
        self._load_all()
        self._harden()

    # -- loading --

    def _register_table(self, base_name: str, file: WorkspaceFile, source: str, create_sql: str | None, df=None) -> None:
        table_name = _sanitize_table_name(base_name)
        existing = {t.table_name for t in self.tables}
        if table_name in existing:
            suffix = 2
            while f"{table_name}_{suffix}" in existing:
                suffix += 1
            table_name = f"{table_name}_{suffix}"

        if df is not None:
            self.conn.register("__tmp_df", df)
            self.conn.execute(f'CREATE TABLE "{table_name}" AS SELECT * FROM __tmp_df')
            self.conn.unregister("__tmp_df")
        else:
            self.conn.execute(f'CREATE TABLE "{table_name}" AS {create_sql}')

        columns_info = self.conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?",
            [table_name],
        ).fetchall()
        row_count = self.conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
        sample = self.conn.execute(f'SELECT * FROM "{table_name}" LIMIT 5').fetchdf()

        self.tables.append(
            TableInfo(
                table_name=table_name,
                file_id=file.file_id,
                file_name=file.file_name,
                source=source,
                row_count=row_count,
                columns=[{"name": c, "type": t} for c, t in columns_info],
                sample_rows=json.loads(sample.to_json(orient="records", date_format="iso")),
            )
        )

    def _load_all(self) -> None:
        for f in self.files:
            p = Path(f.file_path)
            suffix = p.suffix.lower()
            # Uploaded files are stored under a hashed name; derive table names
            # from the original file name so the catalog stays human-readable.
            display_stem = Path(f.file_name).stem or p.stem
            if suffix == ".csv":
                self._register_table(
                    display_stem, f, display_stem,
                    f"SELECT * FROM read_csv_auto('{f.file_path}')",
                )
            elif suffix in (".parquet", ".pq"):
                self._register_table(
                    display_stem, f, display_stem,
                    f"SELECT * FROM read_parquet('{f.file_path}')",
                )
            elif suffix == ".xlsx":
                config = get_excel_load_config(f.file_path)
                df = load_excel_dataframe(f.file_path)
                self._register_table(config.sheet_name, f, config.sheet_name, None, df=df)
            else:
                raise ValueError(f"Unsupported file format: {suffix}")

    def _harden(self) -> None:
        """Disable external access after loading and lock the configuration."""
        self.conn.execute("SET enable_external_access = false")
        self.conn.execute("SET lock_configuration = true")

    # -- catalog --

    def catalog(self) -> dict[str, Any]:
        return {
            "tables": [
                {
                    "table_name": t.table_name,
                    "file_name": t.file_name,
                    "source": t.source,
                    "row_count": t.row_count,
                    "columns": t.columns,
                    "sample_rows": t.sample_rows[:3],
                }
                for t in self.tables
            ]
        }

    # -- query --

    def run_sql(self, sql: str, max_rows: int | None = None, timeout: float | None = None) -> dict[str, Any]:
        """Execute a guarded read-only query. Returns a result dict or raises."""
        settings = get_settings()
        max_rows = max_rows or settings.sql_max_rows
        timeout = timeout or settings.sql_timeout_seconds

        cleaned = validate_sql(sql)

        with self._lock:
            timer = threading.Timer(timeout, self.conn.interrupt)
            timer.start()
            try:
                result_df = self.conn.execute(cleaned).fetchdf()
            except duckdb.InterruptException as exc:
                raise TimeoutError(f"Query exceeded {timeout}s timeout") from exc
            finally:
                timer.cancel()

        truncated = len(result_df) > max_rows
        if truncated:
            result_df = result_df.head(max_rows)

        return {
            "columns": list(result_df.columns),
            "data": json.loads(result_df.to_json(orient="records", date_format="iso")),
            "row_count": len(result_df),
            "truncated": truncated,
        }

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass


# ---------- Registry ----------

_WORKSPACES: dict[str, Workspace] = {}
_REGISTRY_LOCK = threading.Lock()


def get_workspace(session_id: str, files: list[WorkspaceFile]) -> Workspace:
    """Get or build the workspace for a session. Rebuilds if the file set changed."""
    with _REGISTRY_LOCK:
        ws = _WORKSPACES.get(session_id)
        if ws is not None:
            current = [(f.file_id, f.file_path) for f in ws.files]
            wanted = [(f.file_id, f.file_path) for f in files]
            if current == wanted:
                return ws
            ws.close()
        ws = Workspace(session_id, files)
        _WORKSPACES[session_id] = ws
        return ws


def get_existing_workspace(session_id: str) -> Workspace | None:
    with _REGISTRY_LOCK:
        return _WORKSPACES.get(session_id)


def reset_workspace(session_id: str) -> None:
    """Drop the cached workspace (e.g. after adding a file or changing Excel config)."""
    with _REGISTRY_LOCK:
        ws = _WORKSPACES.pop(session_id, None)
        if ws is not None:
            ws.close()
