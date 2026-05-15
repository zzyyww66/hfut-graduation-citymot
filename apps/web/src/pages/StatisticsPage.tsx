import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import {
  Activity, BarChart3, Calendar, Download, Grid3x3,
  LineChart as LineChartIcon, MapPin, Route, Timer, Users, Video,
} from "lucide-react";

import {
  Alert, Button, Card, CardBody, CardHeader, EmptyState,
  EVENT_TYPE_META, EventTypeChip, MetricCard, PageHeader,
  Select, Skeleton, Tab, TabList,
} from "../ui";
import type { EventTypeKey } from "../ui";
import { EChart } from "../ui/chart/EChart";
import { chartLabelColor, chartPalette } from "../ui/chart/echartsTheme";
import {
  downloadTrackEventsCsv, getCameraStatisticsSummary, getHeatmap,
  getRuleEventCounts, getTrafficTrend, getTrajectories, listEventCameras, queryTrackEvents,
} from "../events/eventsApi";
import type { TrajectoryPoint } from "../events/eventsApi";
import type { CameraStatisticsSummary, EventCamera, RuleEventCount, StatisticsSnapshot, TrackEvent } from "../events/types";
import styles from "./StatisticsPage.module.css";

type StatisticsPageProps = { accessToken: string };
type BucketType = "hourly" | "daily";
type PresetKey = "today" | "yesterday" | "7d" | "30d" | "all" | "custom";

const PRESETS: { key: PresetKey; label: string }[] = [
  { key: "today", label: "今日" },
  { key: "yesterday", label: "昨日" },
  { key: "7d", label: "最近 7 天" },
  { key: "30d", label: "最近 30 天" },
  { key: "all", label: "全部时间" },
];
const WEEKDAY_LABELS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
// indigo scale matching --c-primary-soft → --c-primary (ECharts Canvas cannot read CSS vars)
const HEAT_GRADIENT = ["#eef2ff", "#c7d2fe", "#818cf8", "#4f46e5"] as const;
const DEFAULT_PRESET: PresetKey = "all";

// ECharts (Canvas) cannot resolve CSS vars, so mirror --c-evt-* tokens from tokens.css
// into literal hex strings. Keep in sync with tokens.css.
const EVENT_HEX: Record<string, string> = {
  region_entry: "#10b981",
  region_exit: "#0ea5e9",
  line_crossing: "#4f46e5",
  dwell: "#f59e0b",
  wandering: "#a855f7",
  sudden_running: "#ef4444",
  panic_dispersal: "#e11d48",
  abnormal_gathering: "#f97316",
};
const DEMO_STABLE_EVENT_TYPES: EventTypeKey[] = [
  "region_entry", "region_exit", "line_crossing", "dwell",
];

// ── date helpers ──────────────────────────────────────────────────
function toInputDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
    d.getDate(),
  ).padStart(2, "0")}`;
}
function fromInputDate(value: string, endOfDay = false): Date {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, (m ?? 1) - 1, d ?? 1, endOfDay ? 23 : 0, endOfDay ? 59 : 0, endOfDay ? 59 : 0);
}
function applyPreset(key: PresetKey): { start: string; end: string } {
  const now = new Date();
  const endD = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (key === "today") return { start: toInputDate(endD), end: toInputDate(endD) };
  if (key === "yesterday") {
    const y = new Date(endD); y.setDate(endD.getDate() - 1);
    return { start: toInputDate(y), end: toInputDate(y) };
  }
  if (key === "all") return { start: "2026-01-01", end: toInputDate(endD) };
  const days = key === "7d" ? 6 : 29;
  const s = new Date(endD); s.setDate(endD.getDate() - days);
  return { start: toInputDate(s), end: toInputDate(endD) };
}
function windowIso(s: string, e: string) {
  return { startIso: fromInputDate(s).toISOString(), endIso: fromInputDate(e, true).toISOString() };
}
function previousWindowIso(s: string, e: string) {
  const ss = fromInputDate(s); const ee = fromInputDate(e, true);
  const span = ee.getTime() - ss.getTime();
  const prevEnd = new Date(ss.getTime() - 1);
  const prevStart = new Date(prevEnd.getTime() - span);
  return { startIso: prevStart.toISOString(), endIso: prevEnd.toISOString() };
}
function deltaRatio(cur: number, prev: number): number | undefined {
  if (!Number.isFinite(prev) || prev === 0) return cur > 0 ? 1 : undefined;
  return (cur - prev) / prev;
}
function formatNumber(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return new Intl.NumberFormat("zh-CN").format(Math.round(n));
}
function formatDuration(secs: number | null | undefined): string {
  if (secs == null || !Number.isFinite(secs)) return "—";
  if (secs < 60) return `${secs.toFixed(0)}`;
  const m = Math.floor(secs / 60); const s = Math.round(secs % 60);
  return `${m}m${String(s).padStart(2, "0")}`;
}

// ── data ──────────────────────────────────────────────────────────
type ChartsData = {
  snapshots: StatisticsSnapshot[];
  summary: CameraStatisticsSummary | null;
  prevSummary: CameraStatisticsSummary | null;
  grid: number[][];
  trajectories: TrajectoryPoint[][];
  events: TrackEvent[];
  ruleCounts: RuleEventCount[];
};
const EMPTY_DATA: ChartsData = {
  snapshots: [], summary: null, prevSummary: null, grid: [], trajectories: [], events: [], ruleCounts: [],
};

export function StatisticsPage({ accessToken }: StatisticsPageProps) {
  const [cameras, setCameras] = useState<EventCamera[]>([]);
  const [primaryCameraId, setPrimaryCameraId] = useState<string>("");
  const [preset, setPreset] = useState<PresetKey>(DEFAULT_PRESET);
  const initial = applyPreset(DEFAULT_PRESET);
  const [start, setStart] = useState<string>(initial.start);
  const [end, setEnd] = useState<string>(initial.end);
  const [bucketType, setBucketType] = useState<BucketType>("hourly");
  const [data, setData] = useState<ChartsData>(EMPTY_DATA);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listEventCameras({ accessToken })
      .then((cs) => { setCameras(cs); if (cs.length > 0) setPrimaryCameraId(String(cs[0].id)); })
      .catch((e) => setError(e instanceof Error ? e.message : "加载摄像头失败"));
  }, [accessToken]);

  const runQuery = useCallback(async () => {
    if (!primaryCameraId) return;
    const cameraId = Number(primaryCameraId);
    const { startIso, endIso } = windowIso(start, end);
    const prev = previousWindowIso(start, end);
    setLoading(true); setError(null);
    try {
      const [trend, summary, prevSummary, heat, traj, evts, ruleCounts] = await Promise.all([
        getTrafficTrend({ cameraId, start: startIso, end: endIso, bucketType: "hourly" }, { accessToken }),
        getCameraStatisticsSummary({ cameraId, start: startIso, end: endIso }, { accessToken }),
        getCameraStatisticsSummary({ cameraId, start: prev.startIso, end: prev.endIso }, { accessToken }).catch(() => null),
        getHeatmap({ cameraId, start: startIso, end: endIso }, { accessToken }),
        getTrajectories({ cameraId, start: startIso, end: endIso, limit: 80 }, { accessToken }),
        queryTrackEvents({
          cameraIds: [cameraId],
          eventTypes: DEMO_STABLE_EVENT_TYPES,
          start: startIso,
          end: endIso,
          limit: 500,
        }, { accessToken }),
        getRuleEventCounts({ cameraIds: [cameraId], start: startIso, end: endIso }, { accessToken }),
      ]);
      setData({
        snapshots: trend.snapshots,
        summary,
        prevSummary: prevSummary ?? null,
        grid: heat.grid,
        trajectories: traj.trajectories,
        events: evts.events,
        ruleCounts: ruleCounts.items,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "查询失败");
      setData(EMPTY_DATA);
    } finally {
      setLoading(false);
    }
  }, [accessToken, primaryCameraId, start, end]);

  useEffect(() => { if (primaryCameraId) runQuery(); }, [primaryCameraId, runQuery]);

  const handleExport = useCallback(async () => {
    if (!primaryCameraId) return;
    const cameraId = Number(primaryCameraId);
    const { startIso, endIso } = windowIso(start, end);
    try {
      const { blob, fileName } = await downloadTrackEventsCsv(
        { cameraIds: [cameraId], eventTypes: DEMO_STABLE_EVENT_TYPES, start: startIso, end: endIso },
        { accessToken },
      );
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = fileName;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (e) {
      setError(e instanceof Error ? e.message : "导出失败");
    }
  }, [accessToken, primaryCameraId, start, end]);

  const applyPresetKey = (key: PresetKey) => {
    setPreset(key);
    const { start: s, end: e } = applyPreset(key);
    setStart(s); setEnd(e);
  };
  const onDateChange = (which: "start" | "end", value: string) => {
    setPreset("custom");
    if (which === "start") setStart(value); else setEnd(value);
  };

  const hasCamera = !!primaryCameraId;
  const hasData = data.snapshots.length > 0 || data.events.length > 0;

  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="Analytics"
        title="统计分析"
        description="事件趋势、时段热度、空间分布与轨迹洞察"
        actions={
          <Button
            variant="subtle"
            size="sm"
            leftIcon={<Download size={14} strokeWidth={1.8} />}
            onClick={handleExport}
            disabled={!hasCamera}
          >
            导出 CSV
          </Button>
        }
      />

      <Card variant="flat">
        <CardBody density="compact">
          <div className={styles.filterbar}>
            <div className={styles.group}>
              <label className={styles.label}>
                <Video size={12} strokeWidth={1.8} /> 摄像头
              </label>
              <Select value={primaryCameraId} onChange={(e) => setPrimaryCameraId(e.target.value)}>
                <option value="">选择摄像头</option>
                {cameras.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </Select>
            </div>

            <div className={styles.group}>
              <label className={styles.label}>
                <Calendar size={12} strokeWidth={1.8} /> 时间段
              </label>
              <div className={styles.presets}>
                {PRESETS.map((p) => (
                  <button
                    key={p.key}
                    type="button"
                    className={`${styles.preset}${preset === p.key ? " " + styles.presetActive : ""}`}
                    onClick={() => applyPresetKey(p.key)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <input
                type="date"
                className={`ds-input ${styles.datepicker}`}
                value={start}
                max={end || undefined}
                onChange={(e) => onDateChange("start", e.target.value)}
              />
              <span className={styles.sep}>→</span>
              <input
                type="date"
                className={`ds-input ${styles.datepicker}`}
                value={end}
                min={start || undefined}
                onChange={(e) => onDateChange("end", e.target.value)}
              />
            </div>

            <div className={`${styles.group} ${styles.groupRight}`}>
              <label className={styles.label}>粒度</label>
              <TabList variant="segment" aria-label="bucket type">
                <Tab active={bucketType === "hourly"} onSelect={() => setBucketType("hourly")}
                  icon={<Activity size={12} strokeWidth={1.8} />}>按小时</Tab>
                <Tab active={bucketType === "daily"} onSelect={() => setBucketType("daily")}
                  icon={<BarChart3 size={12} strokeWidth={1.8} />}>按日</Tab>
              </TabList>
            </div>
          </div>

          {bucketType === "daily" ? (
            <div style={{ marginTop: "var(--sp-3)" }}>
              <Alert tone="info" title="按日聚合即将上线">
                当前展示仍基于小时粒度的数据。
              </Alert>
            </div>
          ) : null}
        </CardBody>
      </Card>

      {error ? (
        <Alert tone="danger" title="加载失败">{error}</Alert>
      ) : null}

      {!hasCamera ? (
        <Card>
          <CardBody>
            <EmptyState
              icon={<Video size={32} strokeWidth={1.5} />}
              title="选择一台摄像头以开始"
              hint="从上方下拉菜单选择摄像头，所有图表会自动加载。"
            />
          </CardBody>
        </Card>
      ) : (
        <>
          <KpiRow data={data} loading={loading} />
          <ChartGrid data={data} loading={loading} hasData={hasData} />
        </>
      )}
    </section>
  );
}

// ── KPI row ──────────────────────────────────────────────────────
function KpiRow({ data, loading }: { data: ChartsData; loading: boolean }) {
  const { snapshots, summary, prevSummary } = data;

  const sparks = useMemo(() => {
    const n = snapshots.length;
    const pick = (g: (s: StatisticsSnapshot) => number): number[] => {
      if (n === 0) return [];
      const step = Math.max(1, Math.ceil(n / 24));
      const out: number[] = [];
      for (let i = 0; i < n; i += step) out.push(g(snapshots[i]));
      return out.slice(-24);
    };
    return {
      pedestrian: pick((s) => s.pedestrian_count),
      region: pick((s) => s.region_entry_count),
      line: pick((s) => s.line_crossing_count),
      dwell: pick((s) => s.dwell_event_count),
      avgDwell: pick((s) => s.avg_dwell_seconds ?? 0),
    };
  }, [snapshots]);

  if (loading && !summary) {
    return (
      <div className={styles.kpis}>
        {Array.from({ length: 5 }).map((_, i) => (
          <Card key={i}>
            <CardBody density="compact">
              <Skeleton width="60%" height={10} />
              <div style={{ height: 12 }} />
              <Skeleton width="40%" height={28} />
              <div style={{ height: 12 }} />
              <Skeleton width="100%" height={32} />
            </CardBody>
          </Card>
        ))}
      </div>
    );
  }

  const cur = summary; const prev = prevSummary;
  const ic = (Icon: typeof Users) => <Icon size={14} strokeWidth={1.8} />;
  const n = (k: keyof CameraStatisticsSummary) => (cur?.[k] as number | null | undefined) ?? 0;
  const cards: Array<{ label: string; icon: ReactNode; value: string; unit?: string; delta?: number; spark: number[]; color: string }> = [
    { label: "行人总数", icon: ic(Users), value: formatNumber(n("pedestrian_count")),
      delta: deltaRatio(n("pedestrian_count"), (prev?.pedestrian_count ?? 0)),
      spark: sparks.pedestrian, color: "var(--c-primary)" },
    { label: "区域进入", icon: ic(MapPin), value: formatNumber(n("region_entry_count")),
      delta: deltaRatio(n("region_entry_count"), (prev?.region_entry_count ?? 0)),
      spark: sparks.region, color: EVENT_TYPE_META.region_entry.color },
    { label: "越线事件", icon: ic(Route), value: formatNumber(n("line_crossing_count")),
      delta: deltaRatio(n("line_crossing_count"), (prev?.line_crossing_count ?? 0)),
      spark: sparks.line, color: EVENT_TYPE_META.line_crossing.color },
    { label: "滞留事件", icon: ic(Timer), value: formatNumber(n("dwell_event_count")),
      delta: deltaRatio(n("dwell_event_count"), (prev?.dwell_event_count ?? 0)),
      spark: sparks.dwell, color: EVENT_TYPE_META.dwell.color },
    { label: "平均滞留", icon: ic(Activity), value: formatDuration(cur?.avg_dwell_seconds ?? null),
      unit: cur?.avg_dwell_seconds != null && cur.avg_dwell_seconds < 60 ? "s" : undefined,
      delta: deltaRatio(cur?.avg_dwell_seconds ?? 0, prev?.avg_dwell_seconds ?? 0),
      spark: sparks.avgDwell, color: "var(--c-chart-4)" },
  ];

  return (
    <div className={styles.kpis}>
      {cards.map((c) => (
        <MetricCard key={c.label} label={c.label} icon={c.icon} value={c.value} unit={c.unit}
          delta={c.delta} spark={c.spark.length > 0 ? c.spark : undefined} sparkColor={c.color} />
      ))}
    </div>
  );
}

// ── Chart grid ───────────────────────────────────────────────────
function ChartGrid({ data, loading, hasData }: { data: ChartsData; loading: boolean; hasData: boolean }) {
  const ic = (Icon: typeof LineChartIcon) => <Icon size={14} strokeWidth={1.8} />;
  type Slot = { title: string; sub: string; icon: ReactNode; span?: 2; empty: boolean; height: number; render: () => ReactNode };
  const slots: Slot[] = [
    { title: "事件趋势", sub: "按小时聚合 · 双轴", icon: ic(LineChartIcon), span: 2,
      empty: data.snapshots.length === 0, height: 300,
      render: () => <EChart option={buildTrendOption(data.snapshots)} height={300} /> },
    { title: "星期 × 小时热矩阵", sub: "活跃时段分布", icon: ic(Grid3x3),
      empty: data.snapshots.length === 0, height: 280,
      render: () => <EChart option={buildDowHourOption(data.snapshots)} height={280} /> },
    { title: "事件类型分布", sub: "按占比排序", icon: ic(BarChart3),
      empty: data.events.length === 0, height: 280,
      render: () => <EventTypePie events={data.events} /> },
    { title: "规则触发排行", sub: "按规则统计事件次数", icon: ic(Activity),
      empty: data.ruleCounts.length === 0, height: 280,
      render: () => <RuleCountList ruleCounts={data.ruleCounts} /> },
    { title: "空间热力图", sub: "轨迹点密度：颜色越深表示经过越频繁", icon: ic(Grid3x3),
      empty: data.grid.length === 0, height: 280,
      render: () => <EChart option={buildSpatialHeatmapOption(data.grid)} height={280} /> },
    { title: "轨迹可视化", sub: `${data.trajectories.length} 条轨迹`, icon: ic(Route),
      empty: data.trajectories.length === 0, height: 280,
      render: () => <EChart option={buildTrajectoryOption(data.trajectories)} height={280} /> },
  ];
  return (
    <div className={styles.grid}>
      {slots.map((s) => (
        <ChartCard key={s.title} title={s.title} sub={s.sub} icon={s.icon} span={s.span}>
          {loading ? <ChartSkeleton height={s.height} />
            : s.empty ? <ChartEmpty hasData={hasData} />
            : s.render()}
        </ChartCard>
      ))}
    </div>
  );
}

function ChartCard({
  title, sub, icon, span = 1, children,
}: {
  title: string; sub?: string; icon?: ReactNode; span?: 1 | 2; children: ReactNode;
}) {
  return (
    <Card className={span === 2 ? styles.wide : undefined}>
      <CardHeader
        title={
          <span className={styles.cardTitle}>
            {icon ? <span className={styles.cardIcon}>{icon}</span> : null}
            {title}
          </span>
        }
        sub={sub}
      />
      <CardBody density="compact">{children}</CardBody>
    </Card>
  );
}

function ChartSkeleton({ height }: { height: number }) {
  return (
    <div style={{ padding: "var(--sp-2)", display: "grid", gap: 8 }}>
      <Skeleton width="100%" height={height - 40} radius={8} />
      <Skeleton width="50%" height={10} />
    </div>
  );
}

function ChartEmpty({ hasData }: { hasData: boolean }) {
  return (
    <div style={{ padding: "var(--sp-6) 0" }}>
      <EmptyState
        title={hasData ? "此维度暂无数据" : "暂无数据"}
        hint="尝试调整时间段或选择其他摄像头。"
      />
    </div>
  );
}

// ── Event-type pie with side legend using EventTypeChip ──────────
function EventTypePie({ events }: { events: TrackEvent[] }) {
  const counts = useMemo(() => {
    const map = new Map<string, number>();
    for (const e of events) map.set(e.event_type, (map.get(e.event_type) ?? 0) + 1);
    return Array.from(map.entries()).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  }, [events]);
  const total = counts.reduce((acc, [, n]) => acc + n, 0);

  const pieData = counts.map(([key, value], i) => {
    const meta = (EVENT_TYPE_META as Record<string, (typeof EVENT_TYPE_META)[EventTypeKey]>)[key];
    return {
      name: meta?.label ?? key,
      value,
      itemStyle: { color: EVENT_HEX[key] ?? chartPalette[i % chartPalette.length] },
    };
  });

  const option = {
    tooltip: {
      trigger: "item" as const,
      formatter: (p: { name: string; value: number; percent: number }) =>
        `${p.name}<br/>${p.value} · ${p.percent.toFixed(1)}%`,
    },
    legend: { show: false },
    series: [{
      type: "pie",
      radius: ["58%", "82%"],
      center: ["50%", "50%"],
      avoidLabelOverlap: true,
      label: { show: false },
      labelLine: { show: false },
      data: pieData,
    }],
  };

  return (
    <div className={styles.pie}>
      <div className={styles.pieChart}>
        <EChart option={option} height={220} />
      </div>
      <ul className={styles.pieLegend}>
        {counts.map(([key, value]) => {
          const pct = total > 0 ? (value / total) * 100 : 0;
          return (
            <li key={key} className={styles.pieRow}>
              <EventTypeChip type={key} variant="soft" short />
              <span className={styles.pieCount}>{value}</span>
              <span className={styles.piePct}>{pct.toFixed(1)}%</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function RuleCountList({ ruleCounts }: { ruleCounts: RuleEventCount[] }) {
  return (
    <ul className={styles.ruleCounts}>
      {ruleCounts.slice(0, 8).map((item) => (
        <li key={item.rule_id} className={styles.ruleCountRow}>
          <div className={styles.ruleCountMain}>
            <span className={styles.ruleCountName}>{item.rule_name}</span>
            <span className={styles.ruleCountMeta}>
              {item.rule_type === "line" ? "越线规则" : "区域规则"} · 轨迹 {item.unique_track_count}
            </span>
          </div>
          <div className={styles.ruleCountBreakdown}>
            <span>进入 {item.region_entry_count}</span>
            <span>越线 {item.line_crossing_count}</span>
            <span>滞留 {item.dwell_event_count}</span>
          </div>
          <strong>{item.event_count}</strong>
        </li>
      ))}
    </ul>
  );
}

// ── ECharts option builders ──────────────────────────────────────
function buildTrendOption(snapshots: StatisticsSnapshot[]) {
  const xs = snapshots.map((s) => s.bucket_start);
  const fmt = (iso: string) => {
    const d = new Date(iso);
    return `${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:00`;
  };
  const bar = (name: string, pick: (s: StatisticsSnapshot) => number) =>
    ({ name, type: "bar" as const, stack: "events", barMaxWidth: 18, data: snapshots.map(pick) });
  return {
    color: [EVENT_HEX.region_entry, EVENT_HEX.line_crossing, EVENT_HEX.dwell, chartPalette[0]],
    tooltip: { trigger: "axis" as const, axisPointer: { type: "cross" } },
    legend: { show: true, bottom: 0, icon: "roundRect", itemWidth: 10, itemHeight: 6,
      textStyle: { color: chartLabelColor, fontSize: 11 } },
    grid: { left: 48, right: 56, top: 16, bottom: 64, containLabel: true },
    xAxis: { type: "category" as const, data: xs,
      axisLabel: { color: chartLabelColor, fontSize: 11, formatter: (v: string) => fmt(v) } },
    yAxis: [
      { type: "value" as const, name: "事件数", position: "left" as const },
      { type: "value" as const, name: "行人", position: "right" as const, splitLine: { show: false } },
    ],
    dataZoom: [
      { type: "inside" as const, xAxisIndex: 0 },
      { type: "slider" as const, xAxisIndex: 0, height: 16, bottom: 32, borderColor: "transparent" },
    ],
    series: [
      bar("区域进入", (s) => s.region_entry_count),
      bar("越线", (s) => s.line_crossing_count),
      bar("滞留", (s) => s.dwell_event_count),
      { name: "行人数", type: "line", smooth: true, yAxisIndex: 1, showSymbol: false,
        lineStyle: { width: 2 }, areaStyle: { opacity: 0.08 },
        data: snapshots.map((s) => s.pedestrian_count) },
    ],
  };
}

function buildDowHourOption(snapshots: StatisticsSnapshot[]) {
  const matrix: number[][] = Array.from({ length: 7 }, () => Array(24).fill(0));
  const counts: number[][] = Array.from({ length: 7 }, () => Array(24).fill(0));
  for (const s of snapshots) {
    const d = new Date(s.bucket_start);
    matrix[d.getDay()][d.getHours()] += s.total_event_count;
    counts[d.getDay()][d.getHours()] += 1;
  }
  const cells: [number, number, number | "-"][] = [];
  let maxV = 0;
  for (let r = 0; r < 7; r++) for (let c = 0; c < 24; c++) {
    const has = counts[r][c] > 0; const v = matrix[r][c];
    cells.push([c, r, has ? v : "-"]);
    if (has && v > maxV) maxV = v;
  }
  return {
    tooltip: {
      position: "top" as const,
      formatter: (p: { data: [number, number, number | "-"] }) => {
        const [h, d, v] = p.data;
        return `${WEEKDAY_LABELS[d]} · ${String(h).padStart(2, "0")}:00<br/>事件 ${v === "-" ? "无数据" : v}`;
      },
    },
    grid: { left: 48, right: 16, top: 10, bottom: 20, containLabel: true },
    xAxis: {
      type: "category" as const,
      data: Array.from({ length: 24 }, (_, i) => String(i)),
      splitArea: { show: false },
      axisLabel: { color: chartLabelColor, fontSize: 10,
        formatter: (v: string) => (Number(v) % 3 === 0 ? `${v}h` : "") },
    },
    yAxis: { type: "category" as const, data: WEEKDAY_LABELS, splitArea: { show: false },
      axisLabel: { color: chartLabelColor, fontSize: 11 } },
    visualMap: { min: 0, max: Math.max(1, maxV), show: false, inRange: { color: [...HEAT_GRADIENT] } },
    series: [{
      type: "heatmap", data: cells,
      itemStyle: { borderRadius: 2, borderColor: "#fff", borderWidth: 1 },
      emphasis: { itemStyle: { shadowBlur: 6, shadowColor: "rgba(79, 70, 229, 0.35)" } },
    }],
  };
}

function buildSpatialHeatmapOption(grid: number[][]) {
  const rows = grid.length; const cols = grid[0]?.length ?? 0;
  const cells: [number, number, number][] = [];
  let maxV = 0;
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const v = grid[r][c];
    if (v > 0) { cells.push([c, r, v]); if (v > maxV) maxV = v; }
  }
  const range = (n: number) => Array.from({ length: n }, (_, i) => String(i));
  return {
    tooltip: { position: "top" as const,
      formatter: (p: { data: [number, number, number] }) =>
        `x=${p.data[0]} · y=${p.data[1]}<br/>密度 ${p.data[2].toFixed(3)}` },
    grid: { left: 28, right: 16, top: 8, bottom: 32, containLabel: true },
    xAxis: { type: "category" as const, data: range(cols), show: false },
    yAxis: { type: "category" as const, data: range(rows), show: false, inverse: true },
    visualMap: {
      min: 0,
      max: Math.max(0.0001, maxV),
      show: false,
      inRange: { color: [...HEAT_GRADIENT] },
    },
    series: [{ type: "heatmap", data: cells, progressive: 600,
      itemStyle: { borderColor: "transparent" } }],
  };
}

function buildTrajectoryOption(trajectories: TrajectoryPoint[][]) {
  const series = trajectories.map((track, i) => {
    const color = chartPalette[i % chartPalette.length];
    const pts = track.map((p) => [p.x, 1 - p.y]);
    return {
      type: "line" as const, coordinateSystem: "cartesian2d" as const,
      showSymbol: false, smooth: 0.2, silent: true,
      lineStyle: { color, width: 1.2, opacity: 0.55 }, data: pts,
      markPoint: { symbol: "circle", symbolSize: 6, itemStyle: { color },
        data: pts.length > 0 ? [{ coord: pts[0] }, { coord: pts[pts.length - 1] }] : [] },
    };
  });
  return {
    tooltip: { show: false },
    legend: { show: false },
    grid: { left: 8, right: 8, top: 8, bottom: 8, containLabel: false },
    xAxis: { type: "value" as const, min: 0, max: 1, show: false, splitLine: { show: false } },
    yAxis: { type: "value" as const, min: 0, max: 1, show: false, splitLine: { show: false } },
    series,
  };
}
