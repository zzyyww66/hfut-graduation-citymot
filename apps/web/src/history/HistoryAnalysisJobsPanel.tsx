import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronRight, Cpu } from "lucide-react";

import { Badge, Donut, EmptyState } from "../ui";

import styles from "./HistoryAnalysisJobsPanel.module.css";
import type { TrackerOption } from "./historyApi";
import { getAvailableTrackers } from "./historyApi";
import type {
  HistoryAnalysisJobStatus,
  HistoryAnalysisJobSummary,
} from "./types";

type HistoryAnalysisJobsPanelProps = {
  accessToken: string;
  controlsDisabled?: boolean;
  jobs: HistoryAnalysisJobSummary[];
  message?: string | null;
  onRun: (trackerType: string) => void;
};

type ColumnKey = "queued" | "running" | "failed" | "succeeded";

const COLUMNS: Array<{ key: ColumnKey; label: string }> = [
  { key: "queued", label: "排队" },
  { key: "running", label: "运行" },
  { key: "succeeded", label: "完成" },
  { key: "failed", label: "失败" },
];

function columnOf(status: HistoryAnalysisJobStatus): ColumnKey {
  if (status === "queued") return "queued";
  if (status === "processing") return "running";
  if (status === "succeeded") return "succeeded";
  return "failed";
}

export function HistoryAnalysisJobsPanel({
  accessToken,
  controlsDisabled = false,
  jobs,
  message = null,
  onRun,
}: HistoryAnalysisJobsPanelProps) {
  const [trackers, setTrackers] = useState<TrackerOption[]>([]);
  const [selectedTracker, setSelectedTracker] = useState("bytetrack");

  useEffect(() => {
    let cancelled = false;
    getAvailableTrackers(accessToken)
      .then((list) => {
        if (!cancelled) {
          setTrackers(list);
          if (list.length > 0 && !list.some((t) => t.key === selectedTracker)) {
            setSelectedTracker(list[0].key);
          }
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [accessToken]);

  const buckets = useMemo(() => {
    const out: Record<ColumnKey, HistoryAnalysisJobSummary[]> = {
      queued: [],
      running: [],
      succeeded: [],
      failed: [],
    };
    for (const job of jobs) {
      out[columnOf(job.status)].push(job);
    }
    return out;
  }, [jobs]);

  return (
    <section
      data-testid="history-analysis-jobs-panel"
      className={styles.root}
    >
      <div className={styles.runRow}>
        <div className={styles.trackerGroup} role="group" aria-label="选择跟踪算法">
          {trackers.length === 0 ? (
            <Badge tone="neutral" variant="soft">
              <Cpu size={10} strokeWidth={2} /> {selectedTracker}
            </Badge>
          ) : (
            trackers.map((tracker) => (
              <button
                key={tracker.key}
                type="button"
                className={[
                  styles.trackerChip,
                  selectedTracker === tracker.key ? styles.trackerChipActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setSelectedTracker(tracker.key)}
                disabled={controlsDisabled}
              >
                {tracker.label}
              </button>
            ))
          )}
        </div>

        <button
          type="button"
          className={styles.runBtn}
          disabled={controlsDisabled}
          onClick={() => onRun(selectedTracker)}
        >
          重分析
          <ChevronRight size={14} strokeWidth={2} />
        </button>
      </div>

      {message !== null ? (
        <p aria-live="polite" className={styles.message}>
          {message}
        </p>
      ) : null}

      {jobs.length === 0 ? (
        <EmptyState
          icon={<Cpu size={24} strokeWidth={1.6} />}
          title="暂无任务"
          hint="点击上方按钮对此片段启动重分析。"
        />
      ) : (
        <div className={styles.kanban}>
          {COLUMNS.map((col) => {
            const items = buckets[col.key];
            return (
              <div key={col.key} className={styles.column}>
                <div className={styles.columnHead}>
                  <span className={styles.columnLabel}>{col.label}</span>
                  <span className={styles.columnCount}>{items.length}</span>
                </div>
                <div className={styles.columnBody}>
                  {items.length === 0 ? (
                    <span className={styles.empty}>—</span>
                  ) : (
                    items.map((job) => (
                      <JobCard key={job.id} job={job} columnKey={col.key} />
                    ))
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

function JobCard({
  job,
  columnKey,
}: {
  job: HistoryAnalysisJobSummary;
  columnKey: ColumnKey;
}) {
  const progress = Math.max(0, Math.min(100, job.progress_percent)) / 100;
  const isRunning = columnKey === "running";
  const tracker = job.target_result_version_slug.match(/tracker[:_-]?([a-z0-9_-]+)/i)?.[1];
  return (
    <Link
      to={`/history/jobs/${job.id}`}
      className={[
        styles.card,
        isRunning ? styles.cardRunning : "",
      ]
        .filter(Boolean)
        .join(" ")}
    >
      {isRunning ? <span className={styles.shimmer} aria-hidden /> : null}
      <div className={styles.cardMain}>
        <Donut
          value={progress}
          size={32}
          thickness={3}
          color={
            columnKey === "failed"
              ? "var(--c-danger)"
              : columnKey === "succeeded"
                ? "var(--c-success)"
                : "var(--c-primary)"
          }
        />
        <div className={styles.cardText}>
          <span className={styles.cardTitle}>#{job.id}</span>
          <span className={styles.cardSlug} title={job.target_result_version_slug}>
            {job.target_result_version_slug}
          </span>
        </div>
      </div>
      <div className={styles.cardMeta}>
        {tracker ? (
          <Badge tone="neutral" variant="soft">
            <Cpu size={10} strokeWidth={2} /> {tracker}
          </Badge>
        ) : null}
        {job.failure_stage ? (
          <Badge tone="danger" variant="soft">
            {job.failure_stage}
          </Badge>
        ) : null}
      </div>
    </Link>
  );
}
