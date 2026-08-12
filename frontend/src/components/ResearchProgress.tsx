"use client";

import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Circle,
  ClipboardList,
  Loader2,
  RefreshCw,
  ShieldQuestion,
  SkipForward,
  ChevronDown,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { TOOL_LABELS, type ResearchStepDisplay, type StepStatus } from "@/lib/types";

interface ResearchProgressProps {
  steps: ResearchStepDisplay[];
  planning: boolean;
  replanCount: number;
}

function StatusIcon({ status }: { status: StepStatus }) {
  switch (status) {
    case "running":
      return <Loader2 className="w-4 h-4 text-primary animate-spin shrink-0" />;
    case "ok":
      return <CheckCircle2 className="w-4 h-4 text-success shrink-0" />;
    case "failed":
      return <AlertCircle className="w-4 h-4 text-destructive shrink-0" />;
    case "awaiting_approval":
      return <ShieldQuestion className="w-4 h-4 text-amber-600 shrink-0" />;
    case "skipped":
      return <SkipForward className="w-4 h-4 text-muted-foreground shrink-0" />;
    default:
      return <Circle className="w-4 h-4 text-border shrink-0" />;
  }
}

export default function ResearchProgress({
  steps,
  planning,
  replanCount,
}: ResearchProgressProps) {
  const [expanded, setExpanded] = useState<number | null>(null);

  return (
    <div className="bg-card rounded-xl border border-border p-5">
      <div className="flex items-center justify-between mb-4">
        <h3 className="font-semibold text-card-foreground flex items-center gap-2">
          <ClipboardList className="w-4 h-4 text-primary" />
          研究计划
        </h3>
        {replanCount > 0 && (
          <span className="inline-flex items-center gap-1 text-xs text-amber-600 bg-amber-500/10 px-2 py-0.5 rounded-full">
            <RefreshCw className="w-3 h-3" />
            重规划 ×{replanCount}
          </span>
        )}
      </div>

      {planning && steps.length === 0 && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="w-4 h-4 animate-spin text-primary" />
          正在探索数据并制定研究计划…
        </div>
      )}

      {!planning && steps.length === 0 && (
        <p className="text-sm text-muted-foreground">
          提交问题后，Agent 会先制定研究计划，再逐步调用工具执行。
        </p>
      )}

      <ol className="space-y-3">
        {steps.map((step) => (
          <li key={step.id} className="flex items-start gap-2.5">
            <div className="mt-0.5">
              <StatusIcon status={step.status} />
            </div>
            <div className="min-w-0 flex-1">
              <button
                type="button"
                onClick={() =>
                  setExpanded((current) =>
                    current === step.id ? null : step.id
                  )
                }
                className="flex w-full items-start gap-2 text-left"
                aria-expanded={expanded === step.id}
              >
                <span
                  className={cn(
                    "flex-1 text-sm font-medium leading-snug",
                    step.status === "pending" && "text-muted-foreground",
                    step.status === "running" && "text-primary",
                    step.status === "ok" && "text-card-foreground",
                    step.status === "failed" && "text-destructive",
                    step.status === "awaiting_approval" && "text-amber-700",
                    step.status === "skipped" && "text-muted-foreground"
                  )}
                >
                  {step.goal || `步骤 ${step.id}`}
                </span>
                <ChevronDown
                  className={cn(
                    "mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform",
                    expanded === step.id && "rotate-180"
                  )}
                />
              </button>
              <div className="mt-0.5 flex items-center gap-2">
                <span className="text-[11px] px-1.5 py-0.5 rounded bg-muted text-muted-foreground">
                  {TOOL_LABELS[step.tool] ?? step.tool}
                </span>
                {step.status === "failed" && step.error && (
                  <span
                    className="text-[11px] text-destructive truncate"
                    title={step.error}
                  >
                    {step.error}
                  </span>
                )}
              </div>
              {expanded === step.id && (
                <div className="mt-2 space-y-1 rounded-md bg-muted/50 p-2 text-[11px] leading-4 text-muted-foreground">
                  {step.expects && <p>预期：{step.expects}</p>}
                  {step.summary && <p>结果：{step.summary}</p>}
                  {step.elapsed_ms !== undefined && (
                    <p>
                      耗时：{step.elapsed_ms} ms
                      {step.retries ? ` · 重试 ${step.retries} 次` : ""}
                    </p>
                  )}
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
