import type { EChartsCoreOption } from "echarts/core";

export const chartPalette = [
  "#4f46e5",
  "#0ea5e9",
  "#10b981",
  "#f59e0b",
  "#ef4444",
  "#a855f7",
  "#f97316",
  "#06b6d4",
];

export const chartTextColor = "#0f172a";
export const chartAxisColor = "#e5e8ec";
export const chartLabelColor = "#64748b";

export const baseChartOption: EChartsCoreOption = {
  color: chartPalette,
  textStyle: {
    color: chartTextColor,
    fontFamily:
      'Inter, "HarmonyOS Sans SC", "PingFang SC", "Noto Sans SC", "Microsoft YaHei UI", system-ui, sans-serif',
    fontSize: 12,
  },
  animationDuration: 360,
  animationEasing: "cubicOut",
  grid: { left: 40, right: 16, top: 30, bottom: 30, containLabel: true },
  tooltip: {
    trigger: "axis",
    backgroundColor: "#0f172a",
    borderWidth: 0,
    padding: [8, 10],
    textStyle: { color: "#f8fafc", fontSize: 12 },
    axisPointer: { type: "shadow", shadowStyle: { color: "rgba(79, 70, 229, 0.08)" } },
    extraCssText: "border-radius: 6px;",
  },
  legend: {
    type: "scroll",
    bottom: 0,
    icon: "roundRect",
    itemWidth: 10,
    itemHeight: 6,
    itemGap: 18,
    textStyle: { color: chartLabelColor, fontSize: 11 },
  },
  xAxis: {
    type: "category",
    axisLine: { lineStyle: { color: chartAxisColor } },
    axisTick: { show: false },
    axisLabel: { color: chartLabelColor, fontSize: 11 },
    splitLine: { show: false },
  },
  yAxis: {
    type: "value",
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: chartLabelColor, fontSize: 11 },
    splitLine: { lineStyle: { color: chartAxisColor, type: "dashed" } },
  },
};
