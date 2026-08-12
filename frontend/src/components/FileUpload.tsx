"use client";

import { useCallback, useState } from "react";
import { useDropzone } from "react-dropzone";
import { Upload, FileSpreadsheet, Loader2 } from "lucide-react";
import { API_BASE } from "@/lib/utils";
import { cn } from "@/lib/utils";
import type { UploadResponse } from "@/lib/types";

interface FileUploadProps {
  onUploadComplete: (response: UploadResponse) => void;
}

export default function FileUpload({ onUploadComplete }: FileUploadProps) {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const onDrop = useCallback(
    async (acceptedFiles: File[]) => {
      const file = acceptedFiles[0];
      if (!file) return;

      setUploading(true);
      setError(null);

      const formData = new FormData();
      formData.append("file", file);

      try {
        const res = await fetch(`${API_BASE}/api/upload`, {
          method: "POST",
          body: formData,
        });

        if (!res.ok) {
          const body = await res.json();
          throw new Error(body.detail || "Upload failed");
        }

        const data: UploadResponse = await res.json();
        onUploadComplete(data);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Upload failed");
      } finally {
        setUploading(false);
      }
    },
    [onUploadComplete]
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      "text/csv": [".csv"],
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
      "application/octet-stream": [".parquet", ".pq"],
    },
    maxFiles: 1,
    disabled: uploading,
  });

  return (
    <div
      {...getRootProps()}
      className={cn(
        "border-2 border-dashed rounded-2xl p-12 text-center cursor-pointer transition-all duration-200",
        isDragActive
          ? "border-primary bg-accent/50 scale-[1.01]"
          : "border-border hover:border-primary/50 hover:bg-muted/50",
        uploading && "opacity-60 pointer-events-none"
      )}
    >
      <input {...getInputProps()} />
      <div className="flex flex-col items-center gap-4">
        {uploading ? (
          <Loader2 className="w-12 h-12 text-primary animate-spin" />
        ) : isDragActive ? (
          <FileSpreadsheet className="w-12 h-12 text-primary" />
        ) : (
          <Upload className="w-12 h-12 text-muted-foreground" />
        )}
        <div>
          <p className="text-lg font-medium">
            {uploading
              ? "正在上传并解析..."
              : isDragActive
              ? "释放文件以上传"
              : "拖放数据文件到此处，或点击选择"}
          </p>
          <p className="text-sm text-muted-foreground mt-1">
            支持 CSV、Excel、Parquet 格式，最大 100MB
          </p>
        </div>
        {error && (
          <p className="text-sm text-destructive font-medium">{error}</p>
        )}
      </div>
    </div>
  );
}
