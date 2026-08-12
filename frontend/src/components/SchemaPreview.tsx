"use client";

import { Database } from "lucide-react";
import type { SchemaInfo } from "@/lib/types";
import { formatDataValue } from "@/lib/utils";

interface SchemaPreviewProps {
  schema: SchemaInfo;
  fileName: string;
}

export default function SchemaPreview({ schema, fileName }: SchemaPreviewProps) {
  return (
    <div className="bg-card rounded-xl border border-border p-5">
      <div className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 rounded-lg bg-accent flex items-center justify-center">
          <Database className="w-5 h-5 text-primary" />
        </div>
        <div>
          <h3 className="font-semibold text-card-foreground">{fileName}</h3>
          <p className="text-sm text-muted-foreground">
            {schema.row_count.toLocaleString()} 行 · {schema.columns.length} 列 · 表名: {schema.table_name}
          </p>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border">
              <th className="text-left py-2 px-3 text-muted-foreground font-medium">列名</th>
              <th className="text-left py-2 px-3 text-muted-foreground font-medium">类型</th>
              <th className="text-left py-2 px-3 text-muted-foreground font-medium">示例值</th>
            </tr>
          </thead>
          <tbody>
            {schema.columns.map((col) => {
              const sampleRow = schema.sample_rows?.[0];
              const sampleVal = sampleRow ? sampleRow[col.name] : "—";
              return (
                <tr key={col.name} className="border-b border-border/50 last:border-0">
                  <td className="py-2 px-3 font-mono text-card-foreground">{col.name}</td>
                  <td className="py-2 px-3">
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-muted text-muted-foreground text-xs">
                      {col.type}
                    </span>
                  </td>
                  <td className="py-2 px-3 text-muted-foreground truncate max-w-[200px]">
                    {formatDataValue(sampleVal, col.type)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
