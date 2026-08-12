"use client";

import type { QueryResultData } from "@/lib/types";
import { formatDataValue } from "@/lib/utils";

interface DataTableProps {
  data: QueryResultData;
}

export default function DataTable({ data }: DataTableProps) {
  if (!data.columns.length) return null;

  return (
    <div className="bg-card rounded-xl border border-border overflow-hidden">
      <div className="px-4 py-3 bg-muted/50 border-b border-border flex items-center justify-between">
        <span className="text-sm font-medium">查询结果</span>
        <span className="text-xs text-muted-foreground">
          {data.row_count} 行{data.truncated ? "（已截断）" : ""}
        </span>
      </div>
      <div className="overflow-x-auto max-h-[400px] overflow-y-auto scrollbar-thin">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-muted">
            <tr>
              {data.columns.map((col) => (
                <th
                  key={col}
                  className="text-left px-4 py-2 font-medium text-muted-foreground whitespace-nowrap border-b border-border"
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.data.map((row, i) => (
              <tr
                key={i}
                className="border-b border-border/50 last:border-0 hover:bg-muted/30 transition-colors"
              >
                {data.columns.map((col) => (
                  <td
                    key={col}
                    className="px-4 py-2 whitespace-nowrap text-card-foreground max-w-[300px] truncate"
                  >
                    {row[col] == null ? (
                      <span className="text-muted-foreground italic">null</span>
                    ) : (
                      formatDataValue(row[col])
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
