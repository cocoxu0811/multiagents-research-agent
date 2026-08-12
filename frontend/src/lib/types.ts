export interface SchemaColumn {
  name: string;
  type: string;
  description?: string;
  sample_values?: unknown[];
}

export interface SchemaInfo {
  table_name: string;
  row_count: number;
  columns: SchemaColumn[];
  sample_rows?: Record<string, unknown>[];
  data_summary?: string;
}

export interface ExcelSheetInfo {
  name: string;
  role: "raw_data" | "data" | "analysis" | "documentation";
  max_row: number;
  max_column: number;
  min_column: number;
  detected_header_row: number;
  detected_header_depth: 1 | 2;
  estimated_data_rows: number;
  non_empty_columns: number;
  merged_ranges: string[];
  preview: unknown[][];
}

export interface ExcelWorkbookInfo {
  sheets: ExcelSheetInfo[];
  selected_sheet: string | null;
  header_row: number;
  header_depth: 1 | 2;
}

export interface SessionFileInfo {
  file_id: string;
  file_name: string;
}

export interface UploadResponse {
  session_id: string;
  file_id: string;
  file_name: string;
  schema_preview: SchemaInfo | null;
  workbook?: ExcelWorkbookInfo | null;
  files?: SessionFileInfo[];
}

export interface ExcelSelectionResponse {
  schema_preview: SchemaInfo;
  workbook: ExcelWorkbookInfo;
}

export interface AnalysisEvent {
  event:
    | "catalog"
    | "plan"
    | "step_start"
    | "step_end"
    | "replan"
    | "approval_required"
    | "approval_resolved"
    | "artifact"
    | "evidence"
    | "sql_preview"
    | "query_results"
    | "chart"
    | "report"
    | "error"
    | "done";
  agent: string | null;
  data: unknown;
}

export interface QueryResultData {
  columns: string[];
  data: Record<string, unknown>[];
  row_count: number;
  truncated?: boolean;
  label?: string;
}

export type StepStatus =
  | "pending"
  | "running"
  | "awaiting_approval"
  | "ok"
  | "failed"
  | "skipped";

export interface ResearchStepDisplay {
  id: number;
  goal: string;
  tool: string;
  status: StepStatus;
  summary?: string;
  error?: string | null;
  expects?: string;
  elapsed_ms?: number;
  retries?: number;
}

export interface PlanEventData {
  steps: { id: number; goal: string; tool: string; expects?: string }[];
  replan: boolean;
}

export interface StepStartData {
  id: number;
  goal: string;
  tool: string;
}

export interface StepEndData {
  id: number;
  status: "ok" | "failed" | "skipped";
  summary: string;
  error?: string | null;
  retries?: number;
  elapsed_ms?: number;
}

export interface ApprovalRequest {
  type: "python_execution";
  step_id: number;
  goal: string;
  tool: string;
  code: string;
  timeout_seconds: number;
  input_from?: number | number[] | null;
  message: string;
}

export interface ArtifactInfo {
  artifact_id: string;
  session_id: string;
  name: string;
  kind: string;
  media_type: string;
  size_bytes: number;
  created_at: string;
  step_id?: number | null;
  tool?: string | null;
  download_url: string;
}

export interface EvidenceItem {
  step_id: number;
  tool: string;
  goal: string;
  artifact_id?: string | null;
  summary: string;
}

export interface ResearchLogItem {
  id: string;
  timestamp: string;
  event: AnalysisEvent["event"];
  agent: string | null;
  message: string;
}

export const TOOL_LABELS: Record<string, string> = {
  run_sql: "SQL 查询",
  describe: "描述统计",
  correlation: "相关性",
  group_compare: "组间比较",
  trend: "趋势分析",
  anomaly: "异常检测",
  build_chart: "图表",
  run_python_sandbox: "Python 沙箱",
};
