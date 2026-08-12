"use client";

import { useCallback, useMemo, useState } from "react";
import {
  Activity,
  Database,
  Download,
  FileArchive,
  RefreshCw,
} from "lucide-react";
import { API_BASE } from "@/lib/utils";
import { TOOL_LABELS } from "@/lib/types";
import type {
  ArtifactInfo,
  EvidenceItem,
  ResearchLogItem,
} from "@/lib/types";

type Tab = "activity" | "evidence" | "artifacts";

interface ResearchWorkbenchProps {
  sessionId: string;
  logs: ResearchLogItem[];
  evidence: EvidenceItem[];
  artifacts: ArtifactInfo[];
}

const EVENT_LABELS: Record<string, string> = {
  catalog: "数据目录",
  plan: "研究计划",
  step_start: "步骤开始",
  step_end: "步骤完成",
  replan: "重新规划",
  approval_required: "等待审批",
  approval_resolved: "审批完成",
  artifact: "产物生成",
  evidence: "证据汇总",
  report: "报告完成",
  error: "错误",
  done: "研究完成",
};

function formatBytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

export default function ResearchWorkbench({
  sessionId,
  logs,
  evidence,
  artifacts,
}: ResearchWorkbenchProps) {
  const [tab, setTab] = useState<Tab>("activity");
  const [persisted, setPersisted] = useState<ArtifactInfo[]>([]);
  const [refreshing, setRefreshing] = useState(false);

  const refreshArtifacts = useCallback(async () => {
    setRefreshing(true);
    try {
      const response = await fetch(
        `${API_BASE}/api/sessions/${sessionId}/artifacts`
      );
      if (response.ok) {
        const body = (await response.json()) as { artifacts: ArtifactInfo[] };
        setPersisted(body.artifacts);
      }
    } finally {
      setRefreshing(false);
    }
  }, [sessionId]);

  const mergedArtifacts = useMemo(() => {
    const byId = new Map<string, ArtifactInfo>();
    [...persisted, ...artifacts].forEach((item) =>
      byId.set(item.artifact_id, item)
    );
    return [...byId.values()].sort((a, b) =>
      a.created_at.localeCompare(b.created_at)
    );
  }, [persisted, artifacts]);

  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: "activity", label: "活动", count: logs.length },
    { id: "evidence", label: "证据", count: evidence.length },
    { id: "artifacts", label: "产物", count: mergedArtifacts.length },
  ];

  return (
    <section className="overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between border-b border-border px-4 pt-3">
        <h3 className="pb-3 text-sm font-semibold text-card-foreground">
          研究工作台
        </h3>
        <div className="flex" role="tablist" aria-label="研究工作台视图">
          {tabs.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={tab === item.id}
              onClick={() => setTab(item.id)}
              className={`border-b-2 px-2.5 pb-2.5 text-xs font-medium transition-colors ${
                tab === item.id
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-card-foreground"
              }`}
            >
              {item.label}
              {item.count ? (
                <span className="ml-1 text-[10px] opacity-70">{item.count}</span>
              ) : null}
            </button>
          ))}
        </div>
      </div>

      <div className="max-h-[420px] overflow-y-auto p-4">
        {tab === "activity" && (
          <div className="space-y-3">
            {logs.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                研究开始后，这里会按时间展示规划、工具调用和审批记录。
              </p>
            ) : (
              logs.map((item) => (
                <div key={item.id} className="flex gap-2.5">
                  <Activity className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
                      <time>{item.timestamp}</time>
                      <span>{EVENT_LABELS[item.event] ?? item.event}</span>
                      {item.agent && <span>· {item.agent}</span>}
                    </div>
                    <p className="mt-0.5 text-xs leading-5 text-card-foreground">
                      {item.message}
                    </p>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {tab === "evidence" && (
          <div className="space-y-3">
            {evidence.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                研究完成后，结论所依据的步骤和产物会显示在这里。
              </p>
            ) : (
              evidence.map((item) => (
                <article
                  key={`${item.step_id}:${item.artifact_id ?? item.tool}`}
                  className="rounded-lg border border-border p-3"
                >
                  <div className="flex items-center gap-2">
                    <Database className="h-3.5 w-3.5 text-primary" />
                    <span className="text-xs font-semibold">
                      证据 {item.step_id}
                    </span>
                    <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                      {TOOL_LABELS[item.tool] ?? item.tool}
                    </span>
                  </div>
                  <p className="mt-2 text-xs font-medium">{item.goal}</p>
                  <p className="mt-1 line-clamp-4 text-xs leading-5 text-muted-foreground">
                    {item.summary}
                  </p>
                </article>
              ))
            )}
          </div>
        )}

        {tab === "artifacts" && (
          <div className="space-y-2">
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => void refreshArtifacts()}
                disabled={refreshing}
                className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-card-foreground disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
                />
                刷新
              </button>
            </div>
            {mergedArtifacts.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                SQL、统计和 Python 沙箱输出会保存为可下载产物。
              </p>
            ) : (
              mergedArtifacts.map((item) => (
                <div
                  key={item.artifact_id}
                  className="flex items-center gap-2 rounded-lg border border-border p-2.5"
                >
                  <FileArchive className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-medium" title={item.name}>
                      {item.name}
                    </p>
                    <p className="mt-0.5 text-[10px] text-muted-foreground">
                      {item.kind} · {formatBytes(item.size_bytes)}
                    </p>
                  </div>
                  <a
                    href={`${API_BASE}${item.download_url}`}
                    download
                    className="inline-flex h-7 items-center gap-1 rounded-md border border-border px-2 text-[11px] font-medium hover:bg-muted"
                  >
                    <Download className="h-3 w-3" />
                    下载
                  </a>
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </section>
  );
}
