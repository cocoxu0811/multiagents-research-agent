"use client";

import { useState } from "react";
import { Check, Code2, ShieldAlert, X } from "lucide-react";
import type { ApprovalRequest } from "@/lib/types";

interface ApprovalPanelProps {
  request: ApprovalRequest;
  onDecision: (approved: boolean, code: string) => void;
}

export default function ApprovalPanel({
  request,
  onDecision,
}: ApprovalPanelProps) {
  const [code, setCode] = useState(request.code);
  const [submitting, setSubmitting] = useState(false);

  const decide = (approved: boolean) => {
    setSubmitting(true);
    onDecision(approved, code);
  };

  return (
    <section
      className="overflow-hidden rounded-xl border border-amber-500/40 bg-card"
      aria-labelledby="approval-title"
    >
      <div className="flex items-start gap-3 border-b border-amber-500/20 bg-amber-500/10 px-5 py-4">
        <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
        <div>
          <h2 id="approval-title" className="font-semibold text-card-foreground">
            Python 沙箱执行等待审批
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {request.message}
          </p>
        </div>
      </div>

      <div className="space-y-4 p-5">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
          <span>
            <span className="text-muted-foreground">步骤：</span>
            <strong className="font-medium">{request.step_id}</strong>
          </span>
          <span>
            <span className="text-muted-foreground">目标：</span>
            <strong className="font-medium">{request.goal}</strong>
          </span>
          <span>
            <span className="text-muted-foreground">最长运行：</span>
            <strong className="font-medium">{request.timeout_seconds}s</strong>
          </span>
        </div>

        <label className="block">
          <span className="mb-2 flex items-center gap-2 text-sm font-medium">
            <Code2 className="h-4 w-4 text-primary" />
            待执行代码（可在批准前修改）
          </span>
          <textarea
            value={code}
            onChange={(event) => setCode(event.target.value)}
            disabled={submitting}
            spellCheck={false}
            className="min-h-64 w-full resize-y rounded-lg border border-border bg-zinc-950 p-4 font-mono text-xs leading-5 text-zinc-100 outline-none focus:border-primary disabled:opacity-60"
          />
        </label>

        <p className="text-xs text-muted-foreground">
          代码在独立、无外网、只读输入的容器中运行；只能把产物写入
          <code className="mx-1 rounded bg-muted px-1 py-0.5">OUTPUT_DIR</code>。
          拒绝后该步骤会被跳过，研究将使用已有证据继续。
        </p>

        <div className="flex justify-end gap-3">
          <button
            type="button"
            onClick={() => decide(false)}
            disabled={submitting}
            className="inline-flex h-9 items-center gap-2 rounded-lg border border-border px-4 text-sm font-medium hover:bg-muted disabled:opacity-50"
          >
            <X className="h-4 w-4" />
            拒绝并跳过
          </button>
          <button
            type="button"
            onClick={() => decide(true)}
            disabled={submitting || !code.trim()}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            <Check className="h-4 w-4" />
            批准执行
          </button>
        </div>
      </div>
    </section>
  );
}
