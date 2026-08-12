"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";
import type { Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  BarChart3,
  Check,
  Copy,
  FileText,
} from "lucide-react";
import ChartRenderer from "@/components/ChartRenderer";

interface ReportViewProps {
  markdown: string;
  charts?: Record<string, unknown>[];
}

const markdownComponents: Components = {
  h2: ({ children }) => (
    <h2 className="mt-10 mb-4 flex items-center gap-3 text-lg font-semibold tracking-tight text-card-foreground first:mt-0">
      <span className="h-5 w-1 rounded-full bg-primary" aria-hidden="true" />
      {children}
    </h2>
  ),
  h3: ({ children }) => (
    <h3 className="mt-7 mb-3 text-base font-semibold text-card-foreground">
      {children}
    </h3>
  ),
  p: ({ children }) => (
    <p className="my-3 text-[15px] leading-7 text-card-foreground/85">
      {children}
    </p>
  ),
  strong: ({ children }) => (
    <strong className="font-semibold text-card-foreground">{children}</strong>
  ),
  ul: ({ children }) => (
    <ul className="my-4 list-disc space-y-2 pl-5 text-[15px] text-card-foreground/85 marker:text-primary">
      {children}
    </ul>
  ),
  ol: ({ children }) => (
    <ol className="my-4 list-decimal space-y-2 pl-5 text-[15px] text-card-foreground/85 marker:font-semibold marker:text-primary">
      {children}
    </ol>
  ),
  li: ({ children }) => (
    <li className="pl-1 leading-7">{children}</li>
  ),
  blockquote: ({ children }) => (
    <div className="my-5 flex gap-3 rounded-lg border border-warning/30 bg-warning/10 px-4 py-3">
      <AlertTriangle className="mt-1 h-4 w-4 shrink-0 text-warning" />
      <div className="[&>p]:my-0 [&>p]:text-card-foreground">{children}</div>
    </div>
  ),
  table: ({ children }) => (
    <div className="my-5 overflow-x-auto rounded-lg border border-border">
      <table className="w-full min-w-[560px] border-collapse text-left text-sm">
        {children}
      </table>
    </div>
  ),
  thead: ({ children }) => (
    <thead className="bg-muted/70 text-card-foreground">{children}</thead>
  ),
  tbody: ({ children }) => (
    <tbody className="divide-y divide-border bg-card">{children}</tbody>
  ),
  tr: ({ children }) => (
    <tr className="transition-colors hover:bg-muted/35">{children}</tr>
  ),
  th: ({ children }) => (
    <th className="whitespace-nowrap px-4 py-3 font-semibold">{children}</th>
  ),
  td: ({ children }) => (
    <td className="px-4 py-3 text-card-foreground/80">{children}</td>
  ),
  code: ({ children }) => (
    <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[0.9em] text-card-foreground">
      {children}
    </code>
  ),
  hr: () => <hr className="my-8 border-border" />,
};

export default function ReportView({
  markdown,
  charts = [],
}: ReportViewProps) {
  const [copied, setCopied] = useState(false);

  const copyReport = async () => {
    try {
      await navigator.clipboard.writeText(markdown);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="bg-card rounded-xl border border-border overflow-hidden">
      <div className="flex items-center justify-between gap-4 border-b border-border bg-muted/50 px-5 py-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10">
            <FileText className="h-4 w-4 text-primary" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-card-foreground">
              分析报告
            </h2>
            <p className="text-xs text-muted-foreground">
              基于查询结果与统计分析自动生成
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={copyReport}
          className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-card-foreground transition-colors hover:bg-muted"
          aria-label="复制分析报告"
          aria-live="polite"
        >
          {copied ? (
            <Check className="h-3.5 w-3.5 text-success" />
          ) : (
            <Copy className="h-3.5 w-3.5" />
          )}
          {copied ? "已复制" : "复制"}
        </button>
      </div>

      <article className="mx-auto max-w-4xl px-6 py-7 sm:px-8">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={markdownComponents}
        >
          {markdown}
        </ReactMarkdown>

        {charts.length > 0 && (
          <section className="mt-10 border-t border-border pt-8">
            <h2 className="mb-5 flex items-center gap-3 text-lg font-semibold tracking-tight text-card-foreground">
              <span className="flex h-7 w-7 items-center justify-center rounded-md bg-primary/10">
                <BarChart3 className="h-4 w-4 text-primary" />
              </span>
              可视化证据
            </h2>
            <div
              className={
                charts.length === 1
                  ? "grid grid-cols-1"
                  : "grid grid-cols-1 gap-4 xl:grid-cols-2"
              }
            >
              {charts.map((chart, index) => (
                <ChartRenderer
                  key={index}
                  option={chart}
                  height={320}
                  embedded
                />
              ))}
            </div>
          </section>
        )}
      </article>

      <div className="flex items-center justify-between gap-4 border-t border-border bg-muted/30 px-5 py-3 text-xs text-muted-foreground">
        <span>结论仅基于当前数据及其记录口径</span>
        <span>{charts.length} 个图表</span>
      </div>
    </div>
  );
}
