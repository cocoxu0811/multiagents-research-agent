"use client";

import { useMemo, useState } from "react";
import {
  AlertCircle,
  Layers3,
  Loader2,
  TableProperties,
} from "lucide-react";
import { API_BASE } from "@/lib/utils";
import type {
  ExcelSelectionResponse,
  ExcelWorkbookInfo,
} from "@/lib/types";

interface WorkbookSelectorProps {
  sessionId: string;
  fileId?: string | null;
  workbook: ExcelWorkbookInfo;
  onSelectionComplete: (response: ExcelSelectionResponse) => void;
}

const roleLabels: Record<string, string> = {
  raw_data: "原始数据",
  data: "数据表",
  analysis: "分析结果",
  documentation: "说明文档",
};

export default function WorkbookSelector({
  sessionId,
  fileId,
  workbook,
  onSelectionComplete,
}: WorkbookSelectorProps) {
  const [sheetName, setSheetName] = useState(
    workbook.selected_sheet ?? workbook.sheets[0]?.name ?? ""
  );
  const [headerRow, setHeaderRow] = useState(workbook.header_row);
  const [headerDepth, setHeaderDepth] = useState<1 | 2>(
    workbook.header_depth
  );
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const selectedSheet = useMemo(
    () => workbook.sheets.find((sheet) => sheet.name === sheetName),
    [sheetName, workbook.sheets]
  );

  const selectSheet = (name: string) => {
    setSheetName(name);
    const sheet = workbook.sheets.find((item) => item.name === name);
    if (sheet) {
      setHeaderRow(sheet.detected_header_row);
      setHeaderDepth(sheet.detected_header_depth);
    }
    setError(null);
  };

  const applySelection = async () => {
    if (!sheetName) return;
    setApplying(true);
    setError(null);

    try {
      const response = await fetch(
        `${API_BASE}/api/sessions/${sessionId}/excel-selection`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            sheet_name: sheetName,
            header_row: headerRow,
            header_depth: headerDepth,
            file_id: fileId ?? undefined,
          }),
        }
      );
      const body = await response.json();
      if (!response.ok) {
        throw new Error(body.detail || "工作表配置失败");
      }
      onSelectionComplete(body as ExcelSelectionResponse);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "工作表配置失败");
    } finally {
      setApplying(false);
    }
  };

  const previewRows = selectedSheet?.preview ?? [];
  const previewWidth = Math.min(
    8,
    Math.max(0, ...previewRows.map((row) => row.length))
  );

  return (
    <section className="overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between gap-4 border-b border-border bg-muted/50 px-4 py-3">
        <div className="flex items-center gap-2">
          <Layers3 className="h-4 w-4 text-primary" />
          <h2 className="text-sm font-medium text-card-foreground">
            Excel 工作簿
          </h2>
        </div>
        <span className="rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
          {workbook.sheets.length} 个工作表
        </span>
      </div>

      <div className="space-y-4 p-4">
        <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_120px_160px_auto]">
          <label className="space-y-1.5">
            <span className="text-xs font-medium text-muted-foreground">
              分析工作表
            </span>
            <select
              value={sheetName}
              onChange={(event) => selectSheet(event.target.value)}
              disabled={applying}
              className="h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-foreground outline-none transition-colors focus:border-primary disabled:opacity-60"
            >
              {workbook.sheets.map((sheet) => (
                <option key={sheet.name} value={sheet.name}>
                  {sheet.name} · {roleLabels[sheet.role] ?? sheet.role}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1.5">
            <span className="text-xs font-medium text-muted-foreground">
              字段名所在行
            </span>
            <input
              type="number"
              min={1}
              max={Math.max(1, (selectedSheet?.max_row ?? 2) - 1)}
              value={headerRow}
              onChange={(event) =>
                setHeaderRow(Math.max(1, Number(event.target.value)))
              }
              disabled={applying}
              className="h-10 w-full rounded-lg border border-border bg-background px-3 text-sm text-foreground outline-none transition-colors focus:border-primary disabled:opacity-60"
            />
          </label>

          <fieldset className="space-y-1.5">
            <legend className="text-xs font-medium text-muted-foreground">
              表头层级
            </legend>
            <div className="flex h-10 rounded-lg border border-border bg-background p-1">
              {([1, 2] as const).map((depth) => (
                <button
                  key={depth}
                  type="button"
                  onClick={() => setHeaderDepth(depth)}
                  disabled={applying || (depth === 2 && headerRow < 2)}
                  className={`flex-1 rounded-md text-xs font-medium transition-colors disabled:opacity-40 ${
                    headerDepth === depth
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:bg-muted"
                  }`}
                >
                  {depth === 1 ? "单层" : "分组表头"}
                </button>
              ))}
            </div>
          </fieldset>

          <div className="flex items-end">
            <button
              type="button"
              onClick={applySelection}
              disabled={applying || !sheetName}
              className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 md:w-auto"
            >
              {applying ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <TableProperties className="h-4 w-4" />
              )}
              {applying ? "正在解析" : "应用选择"}
            </button>
          </div>
        </div>

        {selectedSheet && (
          <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
            <span>
              类型：
              <strong className="ml-1 font-medium text-card-foreground">
                {roleLabels[selectedSheet.role] ?? selectedSheet.role}
              </strong>
            </span>
            <span>
              预计数据：
              <strong className="ml-1 font-medium text-card-foreground">
                {selectedSheet.estimated_data_rows} 行
              </strong>
            </span>
            <span>
              字段：
              <strong className="ml-1 font-medium text-card-foreground">
                {selectedSheet.non_empty_columns} 列
              </strong>
            </span>
            <span>
              自动识别表头：
              <strong className="ml-1 font-medium text-card-foreground">
                第 {selectedSheet.detected_header_row} 行
              </strong>
            </span>
          </div>
        )}

        {previewRows.length > 0 && previewWidth > 0 && (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="min-w-full border-collapse text-left text-xs">
              <tbody className="divide-y divide-border">
                {previewRows.map((row, rowIndex) => (
                  <tr
                    key={rowIndex}
                    className={rowIndex === 0 ? "bg-muted/70" : "bg-card"}
                  >
                    {Array.from({ length: previewWidth }, (_, columnIndex) => (
                      <td
                        key={columnIndex}
                        className="max-w-56 truncate whitespace-nowrap border-r border-border px-3 py-2 last:border-r-0"
                        title={String(row[columnIndex] ?? "")}
                      >
                        {String(row[columnIndex] ?? "—")}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {error && (
          <div className="flex gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
      </div>
    </section>
  );
}
