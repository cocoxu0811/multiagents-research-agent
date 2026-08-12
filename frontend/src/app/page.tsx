"use client";

import { useCallback, useRef, useState } from "react";
import {
  BarChart3,
  FileUp,
  ListChecks,
  Sparkles,
  Wrench,
} from "lucide-react";
import FileUpload from "@/components/FileUpload";
import WorkbookSelector from "@/components/WorkbookSelector";
import SchemaPreview from "@/components/SchemaPreview";
import ResearchProgress from "@/components/ResearchProgress";
import ResearchWorkbench from "@/components/ResearchWorkbench";
import ApprovalPanel from "@/components/ApprovalPanel";
import SessionFiles from "@/components/SessionFiles";
import SQLPreview from "@/components/SQLPreview";
import DataTable from "@/components/DataTable";
import ChartRenderer from "@/components/ChartRenderer";
import ReportView from "@/components/ReportView";
import ChatInput from "@/components/ChatInput";
import { AnalysisSocket } from "@/lib/websocket";
import type {
  AnalysisEvent,
  ApprovalRequest,
  ArtifactInfo,
  EvidenceItem,
  ExcelSelectionResponse,
  ExcelWorkbookInfo,
  PlanEventData,
  QueryResultData,
  ResearchStepDisplay,
  ResearchLogItem,
  SchemaInfo,
  SessionFileInfo,
  StepEndData,
  StepStartData,
  UploadResponse,
} from "@/lib/types";

function eventMessage(event: AnalysisEvent): string {
  const data = (event.data ?? {}) as Record<string, unknown>;
  switch (event.event) {
    case "catalog":
      return `完成数据目录探索，共识别 ${
        ((data.tables as unknown[]) ?? []).length
      } 张表。`;
    case "plan":
      return `生成研究计划，共 ${((data.steps as unknown[]) ?? []).length} 个步骤。`;
    case "step_start":
      return `开始步骤 ${data.id}：${data.goal ?? data.tool ?? ""}`;
    case "step_end":
      return `步骤 ${data.id} ${data.status === "ok" ? "完成" : data.status === "skipped" ? "已跳过" : "失败"}：${data.summary ?? data.error ?? ""}`;
    case "replan":
      return `步骤 ${data.failed_step ?? ""} 失败，正在根据错误重新规划。`;
    case "approval_required":
      return `步骤 ${data.step_id} 的 Python 沙箱代码等待人工审批。`;
    case "approval_resolved":
      return `步骤 ${data.step_id} 已${data.approved ? "批准" : "拒绝"}。`;
    case "artifact":
      return `生成产物：${data.name ?? data.artifact_id ?? ""}`;
    case "evidence":
      return `汇总 ${((data.items as unknown[]) ?? []).length} 条研究证据。`;
    case "report":
      return "分析报告生成完成。";
    case "error":
      return String(data.message ?? event.data ?? "研究过程发生错误。");
    case "done":
      return "本次研究已完成。";
    default:
      return "";
  }
}

export default function Home() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [fileName, setFileName] = useState<string>("");
  const [files, setFiles] = useState<SessionFileInfo[]>([]);
  const [schema, setSchema] = useState<SchemaInfo | null>(null);
  const [workbook, setWorkbook] = useState<ExcelWorkbookInfo | null>(null);
  const [workbookFileId, setWorkbookFileId] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [steps, setSteps] = useState<ResearchStepDisplay[]>([]);
  const [replanCount, setReplanCount] = useState(0);
  const [sql, setSql] = useState<string | null>(null);
  const [queryResults, setQueryResults] = useState<QueryResultData | null>(null);
  const [charts, setCharts] = useState<Record<string, unknown>[]>([]);
  const [report, setReport] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [approval, setApproval] = useState<ApprovalRequest | null>(null);
  const [artifacts, setArtifacts] = useState<ArtifactInfo[]>([]);
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [logs, setLogs] = useState<ResearchLogItem[]>([]);

  const socketRef = useRef<AnalysisSocket | null>(null);
  const resultsEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    setTimeout(() => resultsEndRef.current?.scrollIntoView({ behavior: "smooth" }), 100);
  };

  const resetResults = () => {
    setSql(null);
    setQueryResults(null);
    setCharts([]);
    setReport(null);
    setErrors([]);
    setSteps([]);
    setPlanning(false);
    setReplanCount(0);
    setApproval(null);
    setArtifacts([]);
    setEvidence([]);
    setLogs([]);
  };

  const handleUpload = useCallback((res: UploadResponse) => {
    setSessionId(res.session_id);
    setFileName(res.file_name);
    setFiles(res.files ?? [{ file_id: res.file_id, file_name: res.file_name }]);
    setSchema(res.schema_preview);
    setWorkbook(res.workbook ?? null);
    setWorkbookFileId(res.workbook ? res.file_id : null);
    resetResults();
  }, []);

  const handleFileAdded = useCallback((res: UploadResponse) => {
    setFiles(res.files ?? []);
    setFileName(res.file_name);
    setSchema(res.schema_preview);
    setWorkbook(res.workbook ?? null);
    setWorkbookFileId(res.workbook ? res.file_id : null);
    resetResults();
  }, []);

  const handleWorkbookSelection = useCallback(
    (response: ExcelSelectionResponse) => {
      setSchema(response.schema_preview);
      setWorkbook(response.workbook);
      resetResults();
    },
    []
  );

  const handleEvent = useCallback((event: AnalysisEvent) => {
    const message = eventMessage(event);
    if (message) {
      setLogs((prev) => [
        ...prev,
        {
          id: `${Date.now()}:${prev.length}`,
          timestamp: new Date().toLocaleTimeString("zh-CN", {
            hour12: false,
          }),
          event: event.event,
          agent: event.agent,
          message,
        },
      ]);
    }

    switch (event.event) {
      case "plan": {
        const data = event.data as PlanEventData;
        const newSteps: ResearchStepDisplay[] = data.steps.map((s) => ({
          ...s,
          status: "pending",
        }));
        setSteps((prev) =>
          data.replan
            ? [...prev.filter((s) => s.status === "ok" || s.status === "failed"), ...newSteps]
            : newSteps
        );
        setPlanning(false);
        scrollToBottom();
        break;
      }

      case "step_start": {
        const data = event.data as StepStartData;
        setSteps((prev) => {
          const exists = prev.some((s) => s.id === data.id);
          if (!exists) {
            return [...prev, { ...data, status: "running" }];
          }
          return prev.map((s) =>
            s.id === data.id ? { ...s, status: "running" } : s
          );
        });
        break;
      }

      case "step_end": {
        const data = event.data as StepEndData;
        setSteps((prev) =>
          prev.map((s) =>
            s.id === data.id
              ? {
                  ...s,
                  status: data.status,
                  summary: data.summary,
                  error: data.error,
                  elapsed_ms: data.elapsed_ms,
                  retries: data.retries,
                }
              : s
          )
        );
        break;
      }

      case "replan":
        setReplanCount((prev) => prev + 1);
        setPlanning(true);
        break;

      case "approval_required": {
        const data = event.data as ApprovalRequest;
        setApproval(data);
        setSteps((prev) =>
          prev.map((step) =>
            step.id === data.step_id
              ? { ...step, status: "awaiting_approval" }
              : step
          )
        );
        break;
      }

      case "approval_resolved":
        setApproval(null);
        break;

      case "artifact": {
        const item = event.data as ArtifactInfo;
        setArtifacts((prev) => {
          const withoutCurrent = prev.filter(
            (existing) => existing.artifact_id !== item.artifact_id
          );
          return [...withoutCurrent, item];
        });
        break;
      }

      case "evidence":
        setEvidence(
          ((event.data as { items?: EvidenceItem[] }).items ?? [])
        );
        break;

      case "sql_preview":
        setSql((event.data as { sql: string }).sql);
        scrollToBottom();
        break;

      case "query_results":
        setQueryResults(event.data as QueryResultData);
        scrollToBottom();
        break;

      case "chart":
        setCharts((prev) => [...prev, event.data as Record<string, unknown>]);
        scrollToBottom();
        break;

      case "report":
        setReport((event.data as { markdown: string }).markdown);
        scrollToBottom();
        break;

      case "error":
        setErrors((prev) => [
          ...prev,
          typeof event.data === "string"
            ? event.data
            : (event.data as { message?: string })?.message || "Unknown error",
        ]);
        setPlanning(false);
        break;

      case "done":
        setRunning(false);
        setPlanning(false);
        break;
    }
  }, []);

  const handleSend = useCallback(
    async (query: string) => {
      if (!sessionId) return;

      setRunning(true);
      resetResults();
      setPlanning(true);

      try {
        if (socketRef.current) {
          socketRef.current.disconnect();
        }

        const socket = new AnalysisSocket(sessionId);
        socketRef.current = socket;

        socket.onEvent(handleEvent);
        await socket.connect();
        socket.send(query);
      } catch {
        setErrors(["无法连接到服务器，请确保后端服务已启动。"]);
        setRunning(false);
        setPlanning(false);
      }
    },
    [sessionId, handleEvent]
  );

  const handleApproval = useCallback((approved: boolean, code: string) => {
    if (!socketRef.current?.connected) {
      setErrors((prev) => [
        ...prev,
        "审批发送失败：WebSocket 已断开，请重新发起研究。",
      ]);
      return;
    }
    socketRef.current.sendApproval(approved, code);
  }, []);

  return (
    <div className="min-h-screen flex flex-col">
      {/* Header */}
      <header className="border-b border-border bg-card/80 backdrop-blur-sm sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-primary flex items-center justify-center">
            <BarChart3 className="w-5 h-5 text-primary-foreground" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight">DataAnalyst AI</h1>
            <p className="text-xs text-muted-foreground">工具型数据研究 Agent</p>
          </div>
        </div>
      </header>

      {/* Main */}
      <main className="flex-1 max-w-7xl mx-auto w-full px-6 py-8 space-y-6">
        {!sessionId ? (
          /* Landing state */
          <div className="flex flex-col items-center justify-center min-h-[60vh] gap-8">
            <div className="text-center space-y-3">
              <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-accent text-primary text-sm font-medium">
                <Sparkles className="w-4 h-4" />
                AI 驱动的数据研究
              </div>
              <h2 className="text-3xl font-bold tracking-tight">
                上传数据，提出问题，获得洞察
              </h2>
              <p className="text-muted-foreground max-w-lg mx-auto">
                研究 Agent 会先探索数据、制定研究计划，再逐步调用 SQL、
                统计和可视化工具执行，每个结论都能追溯到具体证据。
              </p>
            </div>
            <div className="w-full max-w-2xl">
              <FileUpload onUploadComplete={handleUpload} />
            </div>
            <div className="grid grid-cols-3 gap-6 w-full max-w-2xl">
              {[
                { icon: FileUp, title: "多文件工作区", desc: "CSV / Excel / Parquet，支持跨文件分析" },
                { icon: ListChecks, title: "计划驱动", desc: "先规划再执行，失败自动重规划" },
                { icon: Wrench, title: "工具执行", desc: "SQL、统计检验、图表逐步产出证据" },
              ].map((item) => (
                <div
                  key={item.title}
                  className="text-center p-4 rounded-xl bg-card border border-border"
                >
                  <item.icon className="w-8 h-8 text-primary mx-auto mb-2" />
                  <p className="font-medium text-sm">{item.title}</p>
                  <p className="text-xs text-muted-foreground">{item.desc}</p>
                </div>
              ))}
            </div>
          </div>
        ) : (
          /* Research workspace */
          <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_360px] gap-6">
            {/* Left: results panel */}
            <div className="space-y-6 min-w-0">
              {workbook && sessionId && (
                <WorkbookSelector
                  key={`${sessionId}:${workbookFileId ?? ""}`}
                  sessionId={sessionId}
                  fileId={workbookFileId}
                  workbook={workbook}
                  onSelectionComplete={handleWorkbookSelection}
                />
              )}

              {schema && (
                <SchemaPreview schema={schema} fileName={fileName} />
              )}

              {approval && (
                <ApprovalPanel
                  key={approval.step_id}
                  request={approval}
                  onDecision={handleApproval}
                />
              )}

              {sql && <SQLPreview sql={sql} readonly />}

              {queryResults && <DataTable data={queryResults} />}

              {!report &&
                charts.map((chart, i) => (
                  <ChartRenderer key={i} option={chart} />
                ))}

              {report && <ReportView markdown={report} charts={charts} />}

              {errors.length > 0 && (
                <div className="bg-destructive/10 border border-destructive/30 rounded-xl p-4 space-y-1">
                  {errors.map((err, i) => (
                    <p key={i} className="text-sm text-destructive">
                      {err}
                    </p>
                  ))}
                </div>
              )}

              <div ref={resultsEndRef} />

              {/* Chat input */}
              <div className="sticky bottom-4">
                <ChatInput
                  onSend={handleSend}
                  disabled={running}
                  placeholder={
                    running
                      ? "研究 Agent 正在执行计划..."
                      : "输入研究问题，如「对比两个文件中各部门的支出差异」"
                  }
                />
              </div>
            </div>

            {/* Right sidebar */}
            <div className="space-y-4">
              <ResearchProgress
                steps={steps}
                planning={planning}
                replanCount={replanCount}
              />
              <ResearchWorkbench
                sessionId={sessionId}
                logs={logs}
                evidence={evidence}
                artifacts={artifacts}
              />
              <SessionFiles
                sessionId={sessionId}
                files={files}
                disabled={running}
                onFileAdded={handleFileAdded}
              />
              <div className="bg-card rounded-xl border border-border p-4">
                <h3 className="text-sm font-semibold text-card-foreground mb-2">
                  快速提问
                </h3>
                <div className="space-y-2">
                  {[
                    "数据的整体分布情况如何？",
                    "按类别统计各项指标的均值",
                    "找出数据中的异常值并检验组间差异",
                    "展示各维度的趋势变化",
                  ].map((q) => (
                    <button
                      key={q}
                      onClick={() => handleSend(q)}
                      disabled={running}
                      className="w-full text-left text-sm px-3 py-2 rounded-lg bg-muted/50 hover:bg-muted text-card-foreground transition-colors disabled:opacity-50"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
