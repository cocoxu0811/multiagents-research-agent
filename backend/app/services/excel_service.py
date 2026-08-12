"""Excel workbook discovery and configurable table loading."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock
from typing import Any

import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


@dataclass(frozen=True)
class ExcelLoadConfig:
    sheet_name: str
    header_row: int
    header_depth: int
    min_column: int
    max_column: int


@dataclass(frozen=True)
class ExcelSheetInfo:
    name: str
    role: str
    max_row: int
    max_column: int
    min_column: int
    detected_header_row: int
    detected_header_depth: int
    estimated_data_rows: int
    non_empty_columns: int
    merged_ranges: list[str]
    preview: list[list[Any]]


_CONFIGS: dict[str, ExcelLoadConfig] = {}
_MANIFESTS: dict[str, dict[str, Any]] = {}
_LOCK = Lock()


def _normalise_path(file_path: str) -> str:
    return str(Path(file_path).resolve())


def _cell_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _row_values(
    worksheet: Any,
    row_number: int,
    min_column: int,
    max_column: int,
) -> list[Any]:
    return [
        _cell_value(worksheet.cell(row_number, column).value)
        for column in range(min_column, max_column + 1)
    ]


def _used_bounds(worksheet: Any) -> tuple[int, int, int, int]:
    """Return min_row, max_row, min_column and max_column with real values."""
    min_row = worksheet.max_row
    max_row = 1
    min_column = worksheet.max_column
    max_column = 1
    found = False

    for row in worksheet.iter_rows():
        for cell in row:
            if _cell_value(cell.value) is None:
                continue
            found = True
            min_row = min(min_row, cell.row)
            max_row = max(max_row, cell.row)
            min_column = min(min_column, cell.column)
            max_column = max(max_column, cell.column)

    if not found:
        return 1, 1, 1, 1
    return min_row, max_row, min_column, max_column


def _header_score(
    worksheet: Any,
    row_number: int,
    min_column: int,
    max_column: int,
    max_row: int,
) -> float:
    values = _row_values(worksheet, row_number, min_column, max_column)
    non_empty = [value for value in values if value is not None]
    if len(non_empty) < 2:
        return -1.0

    string_values = [value for value in non_empty if isinstance(value, str)]
    unique_ratio = len({str(value).lower() for value in non_empty}) / len(non_empty)
    string_ratio = len(string_values) / len(non_empty)
    width_ratio = len(non_empty) / max(1, max_column - min_column + 1)

    following_rows = []
    for next_row in range(row_number + 1, min(max_row, row_number + 3) + 1):
        row = _row_values(worksheet, next_row, min_column, max_column)
        following_rows.append(sum(value is not None for value in row) / len(row))
    following_density = sum(following_rows) / len(following_rows) if following_rows else 0

    return (
        len(non_empty) * 1.5
        + string_ratio * 3
        + unique_ratio * 2
        + width_ratio * 5
        + following_density * 6
    )


def _detect_header_row(
    worksheet: Any,
    min_row: int,
    max_row: int,
    min_column: int,
    max_column: int,
) -> int:
    candidates = range(min_row, min(max_row, min_row + 19) + 1)
    return max(
        candidates,
        key=lambda row: _header_score(
            worksheet, row, min_column, max_column, max_row
        ),
    )


def _detect_header_depth(
    worksheet: Any,
    header_row: int,
    min_column: int,
    max_column: int,
) -> int:
    if header_row <= 1:
        return 1

    current = _row_values(worksheet, header_row, min_column, max_column)
    previous = _row_values(worksheet, header_row - 1, min_column, max_column)
    current_count = sum(value is not None for value in current)
    previous_count = sum(value is not None for value in previous)

    # A sparse preceding row with textual group labels is usually a section header.
    textual_groups = sum(isinstance(value, str) for value in previous if value is not None)
    if (
        current_count >= 3
        and 1 <= previous_count < current_count
        and textual_groups == previous_count
    ):
        return 2
    return 1


def _classify_sheet(name: str) -> str:
    lowered = name.lower()
    if any(token in lowered for token in ("instruction", "readme", "说明", "指南")):
        return "documentation"
    if any(token in lowered for token in ("raw", "detail", "明细", "原始")):
        return "raw_data"
    if any(token in lowered for token in ("analysis", "report", "dashboard", "分析", "报告")):
        return "analysis"
    return "data"


def _sheet_priority(sheet: ExcelSheetInfo) -> tuple[int, int, int]:
    role_priority = {
        "raw_data": 4,
        "data": 3,
        "analysis": 2,
        "documentation": 1,
    }
    return (
        role_priority.get(sheet.role, 0),
        sheet.estimated_data_rows,
        sheet.non_empty_columns,
    )


def inspect_excel_workbook(file_path: str, *, refresh: bool = False) -> dict[str, Any]:
    """Inspect workbook sheets and recommend the most likely raw-data table."""
    path = _normalise_path(file_path)
    with _LOCK:
        if not refresh and path in _MANIFESTS:
            return _MANIFESTS[path]

    workbook = load_workbook(path, read_only=False, data_only=True)
    sheets: list[ExcelSheetInfo] = []

    try:
        for worksheet in workbook.worksheets:
            min_row, max_row, min_column, max_column = _used_bounds(worksheet)
            header_row = _detect_header_row(
                worksheet, min_row, max_row, min_column, max_column
            )
            header_depth = _detect_header_depth(
                worksheet, header_row, min_column, max_column
            )
            header_values = _row_values(
                worksheet, header_row, min_column, max_column
            )
            non_empty_columns = sum(value is not None for value in header_values)
            preview_start = max(min_row, header_row - header_depth + 1)
            preview = [
                _row_values(worksheet, row, min_column, max_column)
                for row in range(
                    preview_start,
                    min(max_row, header_row + 3) + 1,
                )
            ]

            sheets.append(
                ExcelSheetInfo(
                    name=worksheet.title,
                    role=_classify_sheet(worksheet.title),
                    max_row=max_row,
                    max_column=max_column,
                    min_column=min_column,
                    detected_header_row=header_row,
                    detected_header_depth=header_depth,
                    estimated_data_rows=max(0, max_row - header_row),
                    non_empty_columns=non_empty_columns,
                    merged_ranges=[
                        str(cell_range)
                        for cell_range in list(worksheet.merged_cells.ranges)[:20]
                    ],
                    preview=preview,
                )
            )
    finally:
        workbook.close()

    selected = max(sheets, key=_sheet_priority) if sheets else None
    manifest = {
        "sheets": [asdict(sheet) for sheet in sheets],
        "selected_sheet": selected.name if selected else None,
        "header_row": selected.detected_header_row if selected else 1,
        "header_depth": selected.detected_header_depth if selected else 1,
    }

    with _LOCK:
        _MANIFESTS[path] = manifest

    if selected:
        configure_excel_load(
            path,
            sheet_name=selected.name,
            header_row=selected.detected_header_row,
            header_depth=selected.detected_header_depth,
            min_column=selected.min_column,
            max_column=selected.max_column,
        )

    return manifest


def configure_excel_load(
    file_path: str,
    *,
    sheet_name: str,
    header_row: int,
    header_depth: int = 1,
    min_column: int | None = None,
    max_column: int | None = None,
) -> ExcelLoadConfig:
    """Set how a workbook should be materialised as a DuckDB table."""
    path = _normalise_path(file_path)
    manifest = inspect_excel_workbook(path) if path not in _MANIFESTS else _MANIFESTS[path]
    sheet = next(
        (item for item in manifest["sheets"] if item["name"] == sheet_name),
        None,
    )
    if sheet is None:
        raise ValueError(f"Worksheet not found: {sheet_name}")
    if header_row < 1 or header_row >= sheet["max_row"]:
        raise ValueError(
            f"Header row must be between 1 and {max(1, sheet['max_row'] - 1)}"
        )
    if header_depth not in (1, 2):
        raise ValueError("Header depth must be 1 or 2")
    if header_depth == 2 and header_row < 2:
        raise ValueError("A two-level header requires header_row >= 2")

    config = ExcelLoadConfig(
        sheet_name=sheet_name,
        header_row=header_row,
        header_depth=header_depth,
        min_column=min_column or sheet["min_column"],
        max_column=max_column or sheet["max_column"],
    )
    with _LOCK:
        _CONFIGS[path] = config
        manifest["selected_sheet"] = sheet_name
        manifest["header_row"] = header_row
        manifest["header_depth"] = header_depth
    return config


def get_excel_load_config(file_path: str) -> ExcelLoadConfig:
    path = _normalise_path(file_path)
    with _LOCK:
        config = _CONFIGS.get(path)
    if config is not None:
        return config
    inspect_excel_workbook(path)
    with _LOCK:
        return _CONFIGS[path]


def _unique_columns(columns: list[Any]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for index, value in enumerate(columns, start=1):
        name = str(value).strip() if value is not None else ""
        if not name or name.lower().startswith("unnamed:"):
            name = f"column_{index}"
        count = seen.get(name, 0)
        seen[name] = count + 1
        result.append(name if count == 0 else f"{name}_{count + 1}")
    return result


def _flatten_two_level_header(
    raw: pd.DataFrame,
    header_row_index: int,
) -> tuple[list[str], pd.DataFrame]:
    parent = raw.iloc[header_row_index - 1].copy().ffill()
    child = raw.iloc[header_row_index]
    columns: list[str] = []

    for index, (group, field) in enumerate(zip(parent, child), start=1):
        group_name = "" if pd.isna(group) else str(group).strip().rstrip(">")
        field_name = "" if pd.isna(field) else str(field).strip()
        if group_name and field_name and group_name != field_name:
            columns.append(f"{group_name}__{field_name}")
        else:
            columns.append(field_name or group_name or f"column_{index}")

    return _unique_columns(columns), raw.iloc[header_row_index + 1 :].copy()


def load_excel_dataframe(file_path: str) -> pd.DataFrame:
    """Load the configured worksheet and return a clean rectangular DataFrame."""
    config = get_excel_load_config(file_path)
    usecols = (
        f"{get_column_letter(config.min_column)}:"
        f"{get_column_letter(config.max_column)}"
    )

    if config.header_depth == 1:
        dataframe = pd.read_excel(
            file_path,
            sheet_name=config.sheet_name,
            header=config.header_row - 1,
            usecols=usecols,
            engine="openpyxl",
        )
        dataframe.columns = _unique_columns(list(dataframe.columns))
    else:
        raw = pd.read_excel(
            file_path,
            sheet_name=config.sheet_name,
            header=None,
            usecols=usecols,
            engine="openpyxl",
        )
        dataframe_columns, dataframe = _flatten_two_level_header(
            raw, config.header_row - 1
        )
        dataframe.columns = dataframe_columns

    dataframe = dataframe.dropna(axis=0, how="all").dropna(axis=1, how="all")
    dataframe.columns = _unique_columns(list(dataframe.columns))
    return dataframe.reset_index(drop=True)


def clear_excel_cache(file_path: str | None = None) -> None:
    with _LOCK:
        if file_path is None:
            _CONFIGS.clear()
            _MANIFESTS.clear()
            return
        path = _normalise_path(file_path)
        _CONFIGS.pop(path, None)
        _MANIFESTS.pop(path, None)
