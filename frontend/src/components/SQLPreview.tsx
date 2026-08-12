"use client";

import { useState } from "react";
import { Code2, Check, Pencil, X } from "lucide-react";

interface SQLPreviewProps {
  sql: string;
  onApprove?: (sql: string) => void;
  readonly?: boolean;
}

export default function SQLPreview({
  sql,
  onApprove,
  readonly = false,
}: SQLPreviewProps) {
  const [editing, setEditing] = useState(false);
  const [editedSql, setEditedSql] = useState(sql);

  return (
    <div className="bg-card rounded-xl border border-border overflow-hidden">
      <div className="flex items-center justify-between px-4 py-3 bg-muted/50 border-b border-border">
        <div className="flex items-center gap-2">
          <Code2 className="w-4 h-4 text-primary" />
          <span className="text-sm font-medium">SQL 查询</span>
        </div>
        {!readonly && (
          <div className="flex items-center gap-2">
            {editing ? (
              <>
                <button
                  onClick={() => {
                    setEditing(false);
                    onApprove?.(editedSql);
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg bg-success text-white hover:bg-success/90 transition-colors"
                >
                  <Check className="w-3 h-3" /> 确认执行
                </button>
                <button
                  onClick={() => {
                    setEditing(false);
                    setEditedSql(sql);
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg bg-muted text-muted-foreground hover:bg-border transition-colors"
                >
                  <X className="w-3 h-3" /> 取消
                </button>
              </>
            ) : (
              <>
                <button
                  onClick={() => onApprove?.(sql)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 transition-colors"
                >
                  <Check className="w-3 h-3" /> 执行
                </button>
                <button
                  onClick={() => setEditing(true)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg bg-muted text-muted-foreground hover:bg-border transition-colors"
                >
                  <Pencil className="w-3 h-3" /> 编辑
                </button>
              </>
            )}
          </div>
        )}
      </div>
      {editing ? (
        <textarea
          value={editedSql}
          onChange={(e) => setEditedSql(e.target.value)}
          className="w-full p-4 font-mono text-sm bg-card text-card-foreground focus:outline-none resize-y min-h-[120px]"
          spellCheck={false}
        />
      ) : (
        <pre className="p-4 font-mono text-sm text-card-foreground overflow-x-auto whitespace-pre-wrap">
          {sql}
        </pre>
      )}
    </div>
  );
}
