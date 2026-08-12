"use client";

import ReactEChartsCore from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { BarChart, LineChart, PieChart, ScatterChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  TitleComponent,
  LegendComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([
  BarChart,
  LineChart,
  PieChart,
  ScatterChart,
  GridComponent,
  TooltipComponent,
  TitleComponent,
  LegendComponent,
  CanvasRenderer,
]);

interface ChartRendererProps {
  option: Record<string, unknown>;
  height?: number;
  embedded?: boolean;
}

export default function ChartRenderer({
  option,
  height = 400,
  embedded = false,
}: ChartRendererProps) {
  const polishedOption = {
    color: ["#2563eb", "#0d9488", "#f59e0b", "#7c3aed", "#e11d48"],
    textStyle: {
      fontFamily: "var(--font-geist-sans), system-ui, sans-serif",
    },
    animationDuration: 500,
    ...option,
  };

  return (
    <div
      className={
        embedded
          ? "min-w-0 rounded-lg border border-border bg-muted/20 p-3"
          : "rounded-xl border border-border bg-card p-4"
      }
    >
      <ReactEChartsCore
        echarts={echarts}
        option={polishedOption}
        style={{ height: `${height}px`, width: "100%" }}
        notMerge
        lazyUpdate
      />
    </div>
  );
}
