"""Tests for multi-sheet and multi-row Excel workbook support."""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app
from app.services.excel_service import (
    clear_excel_cache,
    configure_excel_load,
    inspect_excel_workbook,
    load_excel_dataframe,
)
from app.tools.db_tools import clear_connection_cache, execute_sql, inspect_schema


def _build_workbook() -> bytes:
    workbook = Workbook()

    instruction = workbook.active
    instruction.title = "User Instruction"
    instruction.append(["How to use this workbook"])
    instruction.append([])
    instruction.append(["Sheet", "Usage"])
    instruction.append(["raw data_Control Details", "raw data"])

    summary = workbook.create_sheet("analysis_Summary")
    summary.append(["Category", "Amount"])
    summary.append(["Travel", 500])

    raw = workbook.create_sheet("raw data_Control Details")
    raw.merge_cells("B1:G1")
    raw["B1"] = "Corporate Annual Expense Record"
    raw["B2"] = "Basic Information>>"
    raw["E2"] = "Payment Details>>"
    raw.append([None, "Date", "Category", "Department", "Amount", "Currency", "Payment Method"])
    raw.append([None, date(2024, 1, 1), "Travel", "Sales", 1200, "USD", "Credit Card"])
    raw.append([None, date(2024, 1, 2), "Meals", "Finance", 320, "EUR", "Cash"])

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


@pytest.fixture(autouse=True)
def cleanup_excel_caches():
    yield
    clear_connection_cache()
    clear_excel_cache()


@pytest.fixture
def workbook_path(tmp_path: Path) -> str:
    path = tmp_path / "expense-report.xlsx"
    path.write_bytes(_build_workbook())
    return str(path)


def test_discovers_raw_sheet_and_grouped_header(workbook_path: str):
    manifest = inspect_excel_workbook(workbook_path)

    assert manifest["selected_sheet"] == "raw data_Control Details"
    assert manifest["header_row"] == 3
    assert manifest["header_depth"] == 2
    assert len(manifest["sheets"]) == 3

    dataframe = load_excel_dataframe(workbook_path)
    assert dataframe.shape == (2, 6)
    assert "Basic Information__Date" in dataframe.columns
    assert "Payment Details__Amount" in dataframe.columns
    assert dataframe["Payment Details__Amount"].tolist() == [1200, 320]


def test_can_switch_to_another_sheet(workbook_path: str):
    configure_excel_load(
        workbook_path,
        sheet_name="analysis_Summary",
        header_row=1,
        header_depth=1,
    )

    dataframe = load_excel_dataframe(workbook_path)
    assert dataframe.to_dict(orient="records") == [
        {"Category": "Travel", "Amount": 500}
    ]


def test_db_tools_register_selected_excel_sheet(workbook_path: str):
    schema = json.loads(inspect_schema.invoke({"file_path": workbook_path}))

    assert schema["table_name"] == "raw_data_control_details"
    assert schema["row_count"] == 2
    assert schema["sample_rows"][0]["Basic Information__Date"].startswith(
        "2024-01-01"
    )
    assert any(
        column["name"] == "Payment Details__Currency"
        for column in schema["columns"]
    )

    result = json.loads(
        execute_sql.invoke(
            {
                "file_path": workbook_path,
                "sql": (
                    'SELECT "Basic Information__Date" AS payment_date '
                    'FROM "raw_data_control_details" ORDER BY payment_date'
                ),
            }
        )
    )
    assert result["data"][0]["payment_date"].startswith("2024-01-01")
    assert not isinstance(result["data"][0]["payment_date"], int)


def test_upload_returns_workbook_manifest_and_selection_endpoint():
    client = TestClient(app)
    response = client.post(
        "/api/upload",
        files={
            "file": (
                "expense-report.xlsx",
                _build_workbook(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )

    assert response.status_code == 200
    uploaded = response.json()
    assert uploaded["workbook"]["selected_sheet"] == "raw data_Control Details"
    assert uploaded["schema_preview"]["row_count"] == 2

    changed = client.put(
        f"/api/sessions/{uploaded['session_id']}/excel-selection",
        json={
            "sheet_name": "analysis_Summary",
            "header_row": 1,
            "header_depth": 1,
        },
    )

    assert changed.status_code == 200
    assert changed.json()["schema_preview"]["table_name"] == "analysis_summary"
    assert changed.json()["schema_preview"]["row_count"] == 1
