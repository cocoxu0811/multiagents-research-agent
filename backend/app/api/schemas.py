"""Pydantic request / response models for the API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# --- Requests ---

class AnalyzeRequest(BaseModel):
    session_id: str
    query: str
    sql_override: str | None = None


class SQLApprovalRequest(BaseModel):
    session_id: str
    approved: bool
    modified_sql: str | None = None


class ExcelSelectionRequest(BaseModel):
    sheet_name: str
    header_row: int
    header_depth: int = 1
    file_id: str | None = None  # defaults to the session's first .xlsx file


# --- Responses ---

class ExcelSheetInfo(BaseModel):
    name: str
    role: str
    max_row: int
    max_column: int
    min_column: int
    detected_header_row: int
    detected_header_depth: int
    estimated_data_rows: int
    non_empty_columns: int
    merged_ranges: list[str] = Field(default_factory=list)
    preview: list[list[Any]] = Field(default_factory=list)


class ExcelWorkbookInfo(BaseModel):
    sheets: list[ExcelSheetInfo]
    selected_sheet: str | None = None
    header_row: int = 1
    header_depth: int = 1


class SessionFileInfo(BaseModel):
    file_id: str
    file_name: str


class UploadResponse(BaseModel):
    session_id: str
    file_id: str
    file_name: str
    schema_preview: dict[str, Any] | None = None
    workbook: ExcelWorkbookInfo | None = None
    files: list[SessionFileInfo] = Field(default_factory=list)


class ExcelSelectionResponse(BaseModel):
    schema_preview: dict[str, Any]
    workbook: ExcelWorkbookInfo


class AnalysisEvent(BaseModel):
    """A single streaming event pushed over WebSocket."""
    event: str  # agent_start, agent_end, sql_preview, chart, report, error, done
    agent: str | None = None
    data: Any = None


class SessionInfo(BaseModel):
    session_id: str
    file_name: str | None
    created_at: str
    query_count: int


class AnalysisResult(BaseModel):
    session_id: str
    query: str
    plan: list[dict[str, Any]] = Field(default_factory=list)
    step_results: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    chart_specs: list[dict[str, Any]] = Field(default_factory=list)
    report: str | None = None
    error: str | None = None
