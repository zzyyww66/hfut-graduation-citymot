import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ChevronLeft, Film } from "lucide-react";

import { getAnalysisJob } from "../history/historyApi";
import type { HistoryAnalysisJob } from "../history/types";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardBody,
  Donut,
  EmptyState,
  MetricCard,
  PageHeader,
  RelativeTime,
  Skeleton,
  StatusDot,
} from "../ui";

import styles from "./HistoryAnalysisJobDetailPage.module.css";

type HistoryAnalysisJobDetailPageProps = {
  accessToken: string;
};

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "加载分析任务失败。";
}

function buildHistoryHref(job: HistoryAnalysisJob) {
  const params = new URLSearchParams();
  const selectedCameraIds = job.camera_ids.includes(job.primary_camera_id)
    ? job.camera_ids
    : [job.primary_camera_id, ...job.camera_ids];

  params.set("camera_id", String(job.primary_camera_id));
  params.set("anchor_at", job.anchor_at);
  params.set("result_version_id", String(job.target_result_version.id));
  for (const cameraId of selectedCameraIds) {
    params.append("camera_ids", String(cameraId));
  }

  return `/history?${params.toString()}`;
}

const STATUS_META: Record<
  HistoryAnalysisJob["status"],
  { tone: "success" | "warning" | "danger" | "primary" | "neutral"; label: string }
> = {
  queued: { tone: "neutral", label: "排队" },
  processing: { tone: "primary", label: "运行" },
  succeeded: { tone: "success", label: "完成" },
  failed: { tone: "danger", label: "失败" },
};

function formatClock(iso: string | null): string {
  if (iso === null) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}:${String(d.getUTCSeconds()).padStart(2, "0")}`;
}

type AttemptRow = {
  id: number;
  attempt: number;
  worker: string;
  startPct: number;
  widthPct: number;
  status: "processing" | "succeeded" | "failed";
  failPct: number | null;
  heartbeats: number[];
  failureStage: string | null;
  failureReason: string | null;
};

function buildAttempts(job: HistoryAnalysisJob): {
  rows: AttemptRow[];
  axisStart: number;
  axisEnd: number;
} {
  if (job.runs.length === 0) {
    return { rows: [], axisStart: 0, axisEnd: 1 };
  }

  const bounds: number[] = [];
  for (const run of job.runs) {
    const s = run.started_at !== null ? Date.parse(run.started_at) : null;
    const f = run.finished_at !== null ? Date.parse(run.finished_at) : null;
    const h = run.heartbeat_at !== null ? Date.parse(run.heartbeat_at) : null;
    if (s !== null && Number.isFinite(s)) bounds.push(s);
    if (f !== null && Number.isFinite(f)) bounds.push(f);
    if (h !== null && Number.isFinite(h)) bounds.push(h);
  }
  const created = Date.parse(job.created_at);
  if (Number.isFinite(created)) bounds.push(created);
  const finishedJob =
    job.finished_at !== null ? Date.parse(job.finished_at) : NaN;
  if (Number.isFinite(finishedJob)) bounds.push(finishedJob);

  const axisStart = bounds.length > 0 ? Math.min(...bounds) : Date.now();
  const axisEnd =
    bounds.length > 0 ? Math.max(...bounds, axisStart + 1000) : axisStart + 1;
  const span = Math.max(1, axisEnd - axisStart);

  const rows: AttemptRow[] = job.runs.map((run) => {
    const start = run.started_at !== null ? Date.parse(run.started_at) : null;
    const finish =
      run.finished_at !== null ? Date.parse(run.finished_at) : null;
    const heartbeatMs =
      run.heartbeat_at !== null ? Date.parse(run.heartbeat_at) : null;

    const startMs = start !== null && Number.isFinite(start) ? start : axisStart;
    const endMs =
      finish !== null && Number.isFinite(finish) ? finish : axisEnd;
    const startPct = ((startMs - axisStart) / span) * 100;
    const widthPct = Math.max(1, ((endMs - startMs) / span) * 100);
    const heartbeats: number[] = [];
    if (heartbeatMs !== null && Number.isFinite(heartbeatMs)) {
      heartbeats.push(((heartbeatMs - axisStart) / span) * 100);
    }
    const failPct =
      run.status === "failed" && finish !== null && Number.isFinite(finish)
        ? ((finish - axisStart) / span) * 100
        : null;

    return {
      id: run.id,
      attempt: run.attempt_number,
      worker: run.worker_id,
      startPct,
      widthPct,
      status: run.status,
      failPct,
      heartbeats,
      failureStage: run.failure_stage,
      failureReason: run.failure_reason,
    };
  });

  return { rows, axisStart, axisEnd };
}

function buildAxisTicks(startMs: number, endMs: number): Array<{
  pct: number;
  label: string;
}> {
  const span = Math.max(1, endMs - startMs);
  const ticks = 5;
  return Array.from({ length: ticks }, (_, i) => {
    const pct = (i / (ticks - 1)) * 100;
    const ms = startMs + (pct / 100) * span;
    return { pct, label: formatClock(new Date(ms).toISOString()) };
  });
}

export function HistoryAnalysisJobDetailPage({
  accessToken,
}: HistoryAnalysisJobDetailPageProps) {
  const { jobId = "" } = useParams();
  const [job, setJob] = useState<HistoryAnalysisJob | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!/^\d+$/.test(jobId)) {
      setError("无效的分析任务 ID。");
      setJob(null);
      return;
    }

    const parsedJobId = Number.parseInt(jobId, 10);

    let isCancelled = false;

    setError(null);
    setJob(null);

    void getAnalysisJob(accessToken, parsedJobId)
      .then((response) => {
        if (!isCancelled) setJob(response);
      })
      .catch((requestError) => {
        if (!isCancelled) setError(formatErrorMessage(requestError));
      });

    return () => {
      isCancelled = true;
    };
  }, [accessToken, jobId]);

  const { rows, axisStart, axisEnd } = useMemo(() => {
    if (job === null) return { rows: [], axisStart: 0, axisEnd: 1 };
    return buildAttempts(job);
  }, [job]);

  if (error !== null) {
    return (
      <section className={styles.page}>
        <PageHeader
          eyebrow="History · Job"
          title="分析任务"
          description="执行状态 · 失败瀑布"
        />
        <Alert tone="danger" title="加载失败">
          {error}
        </Alert>
      </section>
    );
  }

  if (job === null) {
    return (
      <section className={styles.page}>
        <PageHeader
          eyebrow="History · Job"
          title="分析任务"
          description="执行状态 · 失败瀑布"
        />
        <Skeleton height={120} radius={8} />
        <Skeleton height={80} radius={8} />
        <Skeleton height={200} radius={8} />
      </section>
    );
  }

  const statusMeta = STATUS_META[job.status];
  const progress = Math.max(0, Math.min(1, job.progress_percent / 100));
  const historyHref = buildHistoryHref(job);
  const axisTicks = buildAxisTicks(axisStart, axisEnd);

  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="History · Job"
        title={`分析任务 #${job.id}`}
        description={`${job.target_result_version.display_name} · ${job.target_result_version.slug}`}
        actions={
          <div className={styles.actionsRow}>
            <Link to="/history" className={styles.backLink}>
              <ChevronLeft size={14} strokeWidth={2} />
              返回
            </Link>
            <Link to={historyHref} style={{ textDecoration: "none" }}>
              <Button
                variant="primary"
                size="sm"
                leftIcon={<Film size={12} strokeWidth={2} />}
              >
                在历史中打开
              </Button>
            </Link>
          </div>
        }
      />

      <Card>
        <CardBody density="compact">
          <div className={styles.heroRow}>
            <div className={styles.heroDonut}>
              <Donut
                value={progress}
                size={72}
                thickness={8}
                color={
                  job.status === "failed"
                    ? "var(--c-danger)"
                    : job.status === "succeeded"
                      ? "var(--c-success)"
                      : "var(--c-primary)"
                }
                label={`${Math.round(progress * 100)}%`}
              />
              <div className={styles.heroTitle}>
                <span className={styles.heroId}>#{job.id}</span>
                <span className={styles.heroSub}>
                  摄像头 #{job.primary_camera_id} · 锚点 {formatClock(job.anchor_at)}
                </span>
              </div>
            </div>

            <Badge tone={statusMeta.tone} variant="soft">
              <StatusDot tone={statusMeta.tone} size="sm" pulse={job.status === "processing"} />
              {statusMeta.label}
            </Badge>

            {job.failure_stage ? (
              <Badge tone="danger" variant="soft">
                {job.failure_stage}
              </Badge>
            ) : null}
          </div>
        </CardBody>
      </Card>

      <div className={styles.metricsRow}>
        <MetricCard label="进度" value={Math.round(job.progress_percent)} unit="%" />
        <MetricCard label="尝试" value={job.runs.length} unit="次" />
        <MetricCard
          label="摄像头"
          value={job.camera_ids.length}
          unit="路"
        />
        <MetricCard
          label="完成"
          value={
            job.finished_at ? <RelativeTime value={job.finished_at} /> : "—"
          }
        />
      </div>

      {job.failure_reason !== null || job.requested_note !== null ? (
        <Card>
          <CardBody density="compact">
            {job.failure_reason !== null ? (
              <div className={styles.failBlock}>
                <span className={styles.failLabel}>失败原因</span>
                <span>{job.failure_reason}</span>
              </div>
            ) : null}
            {job.requested_note !== null ? (
              <div style={{ marginTop: 8, fontSize: "var(--fs-xs)", color: "var(--c-text-3)" }}>
                <span
                  style={{
                    fontSize: 10,
                    textTransform: "uppercase",
                    letterSpacing: "0.08em",
                    color: "var(--c-text-3)",
                    marginRight: 6,
                  }}
                >
                  备注
                </span>
                {job.requested_note}
              </div>
            ) : null}
          </CardBody>
        </Card>
      ) : null}

      <Card>
        <CardBody density="compact">
          <h3 className={styles.waterfallTitle}>
            尝试瀑布
            <span className={styles.waterfallHint}>
              {rows.length} 次 · 心跳以灰点显示
            </span>
          </h3>

          {rows.length === 0 ? (
            <EmptyState title="暂无 Worker 尝试" hint="任务尚未调度。" />
          ) : (
            <div className={styles.waterfall}>
              {rows.map((row) => (
                <div key={row.id} className={styles.attemptRow}>
                  <div>
                    <div className={styles.attemptLabel}>#{row.attempt}</div>
                    <div className={styles.attemptWorker}>{row.worker}</div>
                  </div>
                  <div className={styles.attemptBand}>
                    <span
                      className={[
                        styles.attemptSeg,
                        row.status === "succeeded"
                          ? styles.attemptSegSucceeded
                          : row.status === "failed"
                            ? styles.attemptSegFailed
                            : styles.attemptSegProcessing,
                      ].join(" ")}
                      style={{
                        left: `${row.startPct}%`,
                        width: `${row.widthPct}%`,
                      }}
                      aria-hidden
                    />
                    {row.heartbeats.map((pct, index) => (
                      <span
                        key={`hb-${row.id}-${index}`}
                        className={styles.attemptBeat}
                        style={{ left: `${pct}%` }}
                        aria-hidden
                      />
                    ))}
                    {row.failPct !== null ? (
                      <span
                        className={styles.attemptFailFlag}
                        style={{ left: `${row.failPct}%` }}
                        aria-hidden
                      />
                    ) : null}
                  </div>
                  <div className={styles.attemptMeta}>
                    {row.failureStage !== null ? (
                      <Badge tone="danger" variant="soft">
                        {row.failureStage}
                      </Badge>
                    ) : (
                      <Badge
                        tone={
                          row.status === "succeeded"
                            ? "success"
                            : row.status === "failed"
                              ? "danger"
                              : "primary"
                        }
                        variant="soft"
                      >
                        {row.status === "succeeded"
                          ? "成"
                          : row.status === "failed"
                            ? "败"
                            : "跑"}
                      </Badge>
                    )}
                  </div>
                </div>
              ))}

              <div className={styles.axisRow} aria-hidden>
                {axisTicks.map((tick, index) => (
                  <span
                    key={`${index}-${tick.label}`}
                    className={styles.axisTick}
                    style={{ left: `${tick.pct}%` }}
                  >
                    {tick.label}
                  </span>
                ))}
              </div>
            </div>
          )}
        </CardBody>
      </Card>
    </section>
  );
}
