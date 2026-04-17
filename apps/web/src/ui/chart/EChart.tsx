import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import {
  BarChart,
  LineChart,
  PieChart,
  HeatmapChart,
  CustomChart,
  ScatterChart,
} from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  DataZoomComponent,
  MarkLineComponent,
  VisualMapComponent,
  GraphicComponent,
} from "echarts/components";
import type { EChartsCoreOption } from "echarts/core";

import { baseChartOption } from "./echartsTheme";

echarts.use([
  CanvasRenderer,
  BarChart,
  LineChart,
  PieChart,
  HeatmapChart,
  CustomChart,
  ScatterChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  DataZoomComponent,
  MarkLineComponent,
  VisualMapComponent,
  GraphicComponent,
]);

type Props = {
  option: EChartsCoreOption;
  height?: number | string;
  width?: number | string;
  notMerge?: boolean;
  lazyUpdate?: boolean;
  className?: string;
  onEvents?: Record<string, (params: unknown) => void>;
};

function mergeOption(option: EChartsCoreOption): EChartsCoreOption {
  return { ...baseChartOption, ...option } as EChartsCoreOption;
}

export function EChart({
  option,
  height = 280,
  width = "100%",
  notMerge = true,
  lazyUpdate = true,
  className,
  onEvents,
}: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    const instance = echarts.init(ref.current, undefined, { renderer: "canvas" });
    instanceRef.current = instance;

    const resize = () => instance.resize();
    window.addEventListener("resize", resize);

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(resize);
      observer.observe(ref.current);
    }

    return () => {
      window.removeEventListener("resize", resize);
      observer?.disconnect();
      instance.dispose();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const instance = instanceRef.current;
    if (!instance) return;
    instance.setOption(mergeOption(option), { notMerge, lazyUpdate });
  }, [option, notMerge, lazyUpdate]);

  useEffect(() => {
    const instance = instanceRef.current;
    if (!instance || !onEvents) return;
    const entries = Object.entries(onEvents);
    for (const [name, handler] of entries) instance.on(name, handler);
    return () => {
      for (const [name, handler] of entries) instance.off(name, handler);
    };
  }, [onEvents]);

  return (
    <div
      ref={ref}
      className={className}
      style={{
        width: typeof width === "number" ? `${width}px` : width,
        height: typeof height === "number" ? `${height}px` : height,
      }}
    />
  );
}
