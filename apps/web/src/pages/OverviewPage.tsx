import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, AlertTriangle, Clock, Cpu, Timer, Users, Video } from "lucide-react";

import { buildApiUrl } from "../lib/api";
import { listCameras, listEdgeNodes, listStreamSessions } from "../devices/deviceApi";
import type { Camera, EdgeNode, SessionStatus, StreamSession } from "../devices/types";
import { getCameraStatisticsSummary, getTrafficTrend, queryTrackEvents } from "../events/eventsApi";
import type { CameraStatisticsSummary, StatisticsSnapshot } from "../events/types";
import {
  Alert, Badge, Card, CardBody, EmptyState, HealthBar, HealthTrafficLight,
  MetricCard, PageHeader, Skeleton, Sparkline, StatusDot,
} from "../ui";
import { EChart } from "../ui/chart/EChart";
import { chartPalette } from "../ui/chart/echartsTheme";

import styles from "./OverviewPage.module.css";

type OverviewPageProps = { accessToken: string };
type TrafficTone = "on" | "off" | "warn" | "error";
type StatusTone = "success" | "warning" | "danger" | "muted";

const HOURS_24 = 24;

function hoursAgoIso(hours: number): string {
  return new Date(Date.now() - hours * 3600_000).toISOString();
}

function floorToHour(d: Date): Date {
  const c = new Date(d);
  c.setMinutes(0, 0, 0);
  return c;
}

function formatHourLabel(iso: string): string {
  return `${String(new Date(iso).getHours()).padStart(2, "0")}:00`;
}

function buildHourlyAxis(end: Date): string[] {
  const anchor = floorToHour(end).getTime();
  return Array.from({ length: HOURS_24 }, (_, i) =>
    new Date(anchor - (HOURS_24 - 1 - i) * 3600_000).toISOString());
}

function aggregateTrend(axis: string[], perCam: StatisticsSnapshot[][]): number[] {
  const buckets = new Map<string, number>(axis.map((k) => [k, 0]));
  for (const list of perCam) {
    for (const snap of list) {
      const key = floorToHour(new Date(snap.bucket_start)).toISOString();
      if (!buckets.has(key)) continue;
      buckets.set(key, (buckets.get(key) ?? 0) + (snap.total_event_count ?? 0));
    }
  }
  return axis.map((k) => buckets.get(k) ?? 0);
}

function averageDwell(summaries: CameraStatisticsSummary[]): number | null {
  const valid = summaries.filter((s) => s.avg_dwell_seconds != null);
  if (valid.length === 0) return null;
  return valid.reduce((a, s) => a + (s.avg_dwell_seconds ?? 0), 0) / valid.length;
}

function sessionTone(status: SessionStatus): TrafficTone {
  if (status === "running") return "on";
  if (status === "starting" || status === "degraded") return "warn";
  if (status === "failed") return "error";
  return "off";
}

function analysisTone(state: StreamSession["analysis_state"]): TrafficTone {
  if (state === "ready_with_overlay") return "on";
  if (state === "starting_analysis") return "warn";
  if (state === "video_only_degraded") return "error";
  return "off";
}

const STATUS_BADGE: Record<SessionStatus | "idle", { tone: StatusTone; label: string }> = {
  running: { tone: "success", label: "运行" },
  starting: { tone: "warning", label: "启动" },
  degraded: { tone: "warning", label: "降级" },
  failed: { tone: "danger", label: "失败" },
  stopped: { tone: "muted", label: "停止" },
  idle: { tone: "muted", label: "空闲" },
};

function latestSessionFor(cam: Camera, list: StreamSession[]): StreamSession | null {
  return list.filter((s) => s.camera_id === cam.id)
    .sort((a, b) => new Date(b.started_at).getTime() - new Date(a.started_at).getTime())[0] ?? null;
}

function formatDwellValue(sec: number | null): string {
  if (sec == null) return "—";
  return sec < 60 ? sec.toFixed(0) : (sec / 60).toFixed(1);
}

function formatDwellUnit(sec: number | null): string {
  return sec != null && sec >= 60 ? "min" : "s";
}

export function OverviewPage({ accessToken }: OverviewPageProps) {
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [nodes, setNodes] = useState<EdgeNode[]>([]);
  const [sessions, setSessions] = useState<StreamSession[]>([]);
  const [trendValues, setTrendValues] = useState<number[]>([]);
  const [trendAxis, setTrendAxis] = useState<string[]>([]);
  const [eventsTotal, setEventsTotal] = useState<number | null>(null);
  const [avgDwellSeconds, setAvgDwellSeconds] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const [camList, nodeList, sessionList] = await Promise.all([
          listCameras({ accessToken }),
          listEdgeNodes({ accessToken }),
          listStreamSessions({ accessToken }),
        ]);
        if (cancelled) return;
        setCameras(camList); setNodes(nodeList); setSessions(sessionList);
        const end = new Date();
        const start = hoursAgoIso(HOURS_24);
        const endIso = end.toISOString();
        const axis = buildHourlyAxis(end);
        const [trendsPerCam, summaries, eventsResp] = await Promise.all([
          Promise.all(camList.map((c) =>
            getTrafficTrend({ cameraId: c.id, start, end: endIso, bucketType: "hourly" }, { accessToken })
              .then((r) => r.snapshots).catch(() => [] as StatisticsSnapshot[]),
          )),
          Promise.all(camList.map((c) =>
            getCameraStatisticsSummary({ cameraId: c.id, start, end: endIso }, { accessToken })
              .catch(() => null),
          )),
          queryTrackEvents(
            { cameraIds: camList.map((c) => c.id), start, end: endIso, limit: 1, offset: 0 },
            { accessToken },
          ).catch(() => ({ events: [], total_count: 0 })),
        ]);
        if (cancelled) return;
        setTrendAxis(axis);
        setTrendValues(aggregateTrend(axis, trendsPerCam));
        setAvgDwellSeconds(
          averageDwell(summaries.filter((s): s is CameraStatisticsSummary => s !== null)),
        );
        setEventsTotal(eventsResp.total_count);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "加载失败");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [accessToken]);

  const sessionBuckets = useMemo(() => {
    const s: Record<SessionStatus, number> = {
      running: 0, starting: 0, degraded: 0, stopped: 0, failed: 0, idle: 0,
    };
    for (const x of sessions) s[x.status] = (s[x.status] ?? 0) + 1;
    return s;
  }, [sessions]);

  const activeStreams = sessionBuckets.running + sessionBuckets.starting;

  const sessionSegments = useMemo(() => [
    { key: "running", value: sessionBuckets.running, tone: "ok" as const, label: "运行" },
    { key: "starting", value: sessionBuckets.starting, tone: "warn" as const, label: "启动" },
    { key: "degraded", value: sessionBuckets.degraded, tone: "warn" as const, label: "降级" },
    { key: "failed", value: sessionBuckets.failed, tone: "err" as const, label: "失败" },
    { key: "stopped", value: sessionBuckets.stopped + sessionBuckets.idle, tone: "idle" as const, label: "停止" },
  ], [sessionBuckets]);

  const barOption = useMemo(() => ({
    grid: { left: 36, right: 16, top: 16, bottom: 28, containLabel: true },
    tooltip: { trigger: "axis" as const, axisPointer: { type: "shadow" as const } },
    xAxis: { type: "category" as const, data: trendAxis.map(formatHourLabel), axisLabel: { interval: 2 } },
    yAxis: { type: "value" as const, minInterval: 1 },
    series: [{
      type: "bar" as const, data: trendValues, barMaxWidth: 14,
      itemStyle: { color: chartPalette[0], borderRadius: [3, 3, 0, 0] },
    }],
  }), [trendAxis, trendValues]);

  const hasCameras = cameras.length > 0;
  const hasError = !!error;
  const hasTrend = trendValues.some((v) => v > 0);

  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="Overview"
        title="系统总览"
        description="健康度、设备状态与最近 24 小时事件摘要"
        actions={
          <span className={styles.statusInline}>
            <StatusDot tone={hasError ? "danger" : "success"} size="sm" pulse={!hasError} />
            <span>{hasError ? "部分服务异常" : "系统正常"}</span>
          </span>
        }
      />

      {hasError ? (
        <Alert tone="danger" title="加载失败" icon={<AlertTriangle size={16} strokeWidth={2} />}>
          {error}
        </Alert>
      ) : null}

      <Card>
        <CardBody density="compact">
          <div className={styles.cardHead}>
            <div className={styles.cardHeadMeta}>
              <h2 className={styles.cardHeadTitle}>流会话健康</h2>
              <span className={styles.cardHeadHint}>共 {sessions.length} 条会话</span>
            </div>
            <div className={styles.legend}>
              <LegendItem tone="success" label="运行" value={sessionBuckets.running} />
              <LegendItem tone="warning" label="启动" value={sessionBuckets.starting} />
              <LegendItem tone="warning" label="降级" value={sessionBuckets.degraded} />
              <LegendItem tone="danger" label="失败" value={sessionBuckets.failed} />
              <LegendItem tone="muted" label="停止" value={sessionBuckets.stopped + sessionBuckets.idle} />
            </div>
          </div>
          {loading && sessions.length === 0
            ? <Skeleton height={10} radius={6} />
            : <HealthBar segments={sessionSegments} total={Math.max(sessions.length, 1)} />}
        </CardBody>
      </Card>

      <div className={styles.kpiRow}>
        <MetricCard label="摄像头" icon={<Video size={14} strokeWidth={1.8} />}
          value={cameras.length} unit="台"
          footer={<span className={styles.metricFoot}>已注册设备</span>} />
        <MetricCard label="活跃流" icon={<Activity size={14} strokeWidth={1.8} />}
          value={activeStreams} unit={`/ ${sessions.length}`}
          footer={<span className={styles.metricFoot}>运行 + 启动中</span>} />
        <MetricCard label="边缘节点" icon={<Cpu size={14} strokeWidth={1.8} />}
          value={nodes.length} unit="个"
          footer={<span className={styles.metricFoot}>在册节点</span>} />
        <MetricCard label="24h 事件" icon={<Users size={14} strokeWidth={1.8} />}
          value={eventsTotal ?? (loading ? "—" : 0)}
          spark={trendValues.length > 0 ? trendValues : undefined}
          footer={<span className={styles.metricFoot}>含全部事件类型</span>} />
        <MetricCard label="平均滞留" icon={<Timer size={14} strokeWidth={1.8} />}
          value={formatDwellValue(avgDwellSeconds)} unit={formatDwellUnit(avgDwellSeconds)}
          footer={<span className={styles.metricFoot}>按摄像头均值</span>} />
      </div>

      <Card>
        <CardBody>
          <div className={styles.cardHead}>
            <div>
              <h2 className={styles.cardHeadTitle}>摄像头状态</h2>
              <span className={styles.cardHeadHint}>点击进入实时监控</span>
            </div>
            <Badge tone="neutral" variant="soft">{cameras.length}</Badge>
          </div>
          {loading && !hasCameras ? (
            <div className={styles.skeletonGrid}>
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className={styles.skeletonCard}>
                  <Skeleton height={101} radius={6} />
                  <Skeleton height={12} width="70%" />
                  <Skeleton height={10} width="40%" />
                </div>
              ))}
            </div>
          ) : !hasCameras ? (
            <EmptyState
              icon={<Video size={28} strokeWidth={1.5} />}
              title="还没有注册摄像头"
              hint="请前往设备管理注册第一台摄像头"
              action={<Link to="/devices" className={styles.emptyAction}>去设备管理</Link>}
            />
          ) : (
            <div className={styles.grid}>
              {cameras.map((cam) => (
                <CameraTile
                  key={cam.id}
                  camera={cam}
                  session={latestSessionFor(cam, sessions)}
                  accessToken={accessToken}
                />
              ))}
            </div>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardBody>
          <div className={styles.cardHead}>
            <div>
              <h2 className={styles.cardHeadTitle}>最近 24 小时事件</h2>
              <span className={styles.cardHeadHint}>
                <Clock size={12} strokeWidth={1.8} />
                逐小时汇总
              </span>
            </div>
            {trendValues.length > 0 ? <Sparkline data={trendValues} width={160} height={28} /> : null}
          </div>
          {loading && trendValues.length === 0 ? (
            <Skeleton height={200} radius={8} />
          ) : !hasTrend ? (
            <EmptyState icon={<Activity size={28} strokeWidth={1.5} />}
              title="过去 24 小时无事件记录"
              hint="等待数据生成或检查事件规则配置" />
          ) : (
            <EChart option={barOption} height={220} />
          )}
        </CardBody>
      </Card>
    </section>
  );
}

function LegendItem({ tone, label, value }: { tone: StatusTone; label: string; value: number }) {
  return (
    <span className={styles.legendItem}>
      <StatusDot tone={tone} size="sm" />
      <span>{label}</span>
      <span className={styles.legendValue}>{value}</span>
    </span>
  );
}

function CameraTile({
  camera,
  session,
  accessToken,
}: {
  camera: Camera;
  session: StreamSession | null;
  accessToken: string;
}) {
  const stream = session ? sessionTone(session.status) : "off";
  const analysis = session ? analysisTone(session.analysis_state) : "off";
  const badge = STATUS_BADGE[session?.status ?? "idle"];
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!accessToken) {
      return;
    }
    let cancelled = false;
    let objectUrl: string | null = null;
    (async () => {
      try {
        const url = await buildApiUrl(`/devices/cameras/${camera.id}/thumbnail.jpg`);
        const res = await fetch(url, {
          headers: { Authorization: `Bearer ${accessToken}` },
        });
        if (cancelled || !res.ok) {
          return;
        }
        const blob = await res.blob();
        if (cancelled) {
          return;
        }
        objectUrl = URL.createObjectURL(blob);
        setThumbUrl(objectUrl);
      } catch {
        // Leave the icon placeholder in place.
      }
    })();
    return () => {
      cancelled = true;
      if (objectUrl !== null) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [accessToken, camera.id]);

  return (
    <Link to="/realtime" className={styles.cameraLink} aria-label={`打开 ${camera.name} 实时监控`}>
      <article className={styles.cameraCard}>
        <div className={styles.thumb}>
          {thumbUrl === null ? (
            <div className={styles.thumbIcon}><Video size={22} strokeWidth={1.5} /></div>
          ) : (
            <img
              src={thumbUrl}
              alt={`${camera.name} 首帧缩略图`}
              className={styles.thumbImg}
              loading="lazy"
              decoding="async"
            />
          )}
          <div className={styles.thumbBadge}>
            <StatusDot tone={badge.tone} size="sm" />
            <span>{badge.label}</span>
          </div>
        </div>
        <div className={styles.cameraFoot}>
          <div className={styles.cameraText}>
            <div className={styles.cameraName} title={camera.name}>{camera.name}</div>
            <div className={styles.cameraSlug} title={camera.slug}>{camera.slug}</div>
          </div>
          <HealthTrafficLight stream={stream} recording="off" analysis={analysis} compact />
        </div>
      </article>
    </Link>
  );
}
