"use client";

import { useRef, useState } from "react";
import { FileSpreadsheet, Loader2, Plus } from "lucide-react";
import { API_BASE } from "@/lib/utils";
import type { SessionFileInfo, UploadResponse } from "@/lib/types";

interface SessionFilesProps {
  sessionId: string;
  files: SessionFileInfo[];
  disabled?: boolean;
  onFileAdded: (response: UploadResponse) => void;
}

export default function SessionFiles({
  sessionId,
  files,
  disabled,
  onFileAdded,
}: SessionFilesProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFile = async (file: File) => {
    setUploading(true);
    setError(null);
    const formData = new FormData();
    formData.append("file", file);

    try {
      const res = await fetch(`${API_BASE}/api/sessions/${sessionId}/files`, {
        method: "POST",
        body: formData,
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body.detail || "文件添加失败");
      }
      onFileAdded(body as UploadResponse);
    } catch (e) {
      setError(e instanceof Error ? e.message : "文件添加失败");
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  return (
    <div className="bg-card rounded-xl border border-border p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-card-foreground">数据文件</h3>
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          disabled={disabled || uploading}
          className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:opacity-80 disabled:opacity-40"
        >
          {uploading ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Plus className="w-3.5 h-3.5" />
          )}
          添加文件
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".csv,.xlsx,.parquet,.pq"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) handleFile(f);
          }}
        />
      </div>

      <ul className="space-y-1.5">
        {files.map((f) => (
          <li
            key={f.file_id}
            className="flex items-center gap-2 text-sm text-card-foreground"
          >
            <FileSpreadsheet className="w-4 h-4 text-muted-foreground shrink-0" />
            <span className="truncate" title={f.file_name}>
              {f.file_name}
            </span>
          </li>
        ))}
      </ul>

      {files.length > 1 && (
        <p className="mt-2 text-[11px] text-muted-foreground">
          多个文件已注册到同一工作区，可在提问中要求跨文件对比或关联分析。
        </p>
      )}

      {error && <p className="mt-2 text-xs text-destructive">{error}</p>}
    </div>
  );
}
