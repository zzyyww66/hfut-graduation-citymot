import { Camera as CameraIcon, Clock } from "lucide-react";

import { Badge, Donut, RelativeTime } from "../ui";

import styles from "./HistoryDetailSummary.module.css";
import type { HistoryWorkspaceSnapshot } from "./types";

type HistoryDetailSummaryProps = {
  detailSummary: HistoryWorkspaceSnapshot["detail_summary"];
  exportCapabilities: HistoryWorkspaceSnapshot["export_capabilities"];
  serverTime: string;
};

function formatClock(iso: string) {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "--:--";
  const d = new Date(ms);
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

function hasDistinctActiveVersion(
  detailSummary: HistoryWorkspaceSnapshot["detail_summary"],
) {
  return (
    detailSummary.active_monitoring_result_version_id !== null &&
    detailSummary.active_monitoring_result_version_slug !== null &&
    (detailSummary.active_monitoring_result_version_id !==
      detailSummary.result_version_id ||
      detailSummary.active_monitoring_result_version_slug !==
        detailSummary.result_version_slug)
  );
}

function computeAlignmentRate(
  warnings: number,
  windowStart: string,
  windowEnd: string,
) {
  // Estimate total frames by assuming 25 fps reasonable default cap
  // Since exact total is not in payload, derive a normalized rate:
  // rate = max(0, 1 - warnings / reference). reference = window seconds * 5
  const seconds = Math.max(
    1,
    Math.round((Date.parse(windowEnd) - Date.parse(windowStart)) / 1000),
  );
  const reference = seconds * 5;
  const clamped = Math.max(0, Math.min(1, 1 - warnings / reference));
  return clamped;
}

export function HistoryDetailSummary({
  detailSummary,
  exportCapabilities,
  serverTime,
}: HistoryDetailSummaryProps) {
  const currentVersionLabel =
    detailSummary.result_version_slug ??
    (detailSummary.result_version_id !== null
      ? `#${detailSummary.result_version_id}`
      : "默认");
  const activeMonitoringVersionLabel =
    detailSummary.active_monitoring_result_version_slug ??
    (detailSummary.active_monitoring_result_version_id !== null
      ? `#${detailSummary.active_monitoring_result_version_id}`
      : null);
  const alignmentRate = computeAlignmentRate(
    detailSummary.alignment_warning_count_total,
    detailSummary.window_start,
    detailSummary.window_end,
  );
  const alignmentPercent = Math.round(alignmentRate * 100);
  const showActive = hasDistinctActiveVersion(detailSummary);

  return (
    <section data-testid="history-detail-summary" className={styles.root}>
      <div className={styles.grid}>
        {/* camera */}
        <div className={styles.tile}>
          <span className={styles.label}>相机</span>
          <div className={styles.camera}>
            <span className={styles.cameraThumb} aria-hidden>
              <CameraIcon size={12} strokeWidth={1.8} />
            </span>
            <span className={styles.value} title={detailSummary.primary_camera_name}>
              {detailSummary.primary_camera_name}
            </span>
          </div>
        </div>

        {/* time range */}
        <div className={styles.tile}>
          <span className={styles.label}>时间范围</span>
          <span className={`${styles.value} ${styles.mono}`}>
            {formatClock(detailSummary.window_start)}—
            {formatClock(detailSummary.window_end)}
          </span>
        </div>

        {/* versions */}
        <div className={`${styles.tile} ${styles.tileWide}`}>
          <span className={styles.label}>分析版本</span>
          <div className={styles.badgeRow}>
            <Badge tone="primary" variant="soft">
              {currentVersionLabel}
            </Badge>
            {showActive && activeMonitoringVersionLabel !== null ? (
              <Badge tone="info" variant="soft" title="当前监控使用的版本">
                激活 · {activeMonitoringVersionLabel}
              </Badge>
            ) : null}
          </div>
        </div>

        {/* alignment donut */}
        <div className={styles.tile}>
          <span className={styles.label}>对齐率</span>
          <div className={styles.donutRow}>
            <Donut
              value={alignmentRate}
              size={40}
              thickness={4}
              color={
                alignmentRate >= 0.95
                  ? "var(--c-success)"
                  : alignmentRate >= 0.8
                    ? "var(--c-warning)"
                    : "var(--c-danger)"
              }
            />
            <div className={styles.donutText}>
              <span className={styles.donutPercent}>{alignmentPercent}%</span>
              <span className={styles.donutHint}>
                {detailSummary.alignment_warning_count_total} 次偏差
              </span>
            </div>
          </div>
        </div>

        {/* server time */}
        <div className={styles.tile}>
          <span className={styles.label}>
            <Clock size={10} strokeWidth={2} style={{ marginRight: 3 }} />
            服务器
          </span>
          <span className={styles.value}>
            <RelativeTime value={serverTime} />
          </span>
        </div>

        {/* export capability tiles */}
        <div className={`${styles.tile} ${styles.tileWide}`}>
          <span className={styles.label}>导出能力</span>
          <div className={styles.badgeRow}>
            <Badge
              tone={exportCapabilities.snapshot ? "success" : "neutral"}
              variant="soft"
            >
              截图 {exportCapabilities.snapshot ? "可用" : "不可用"}
            </Badge>
            <Badge
              tone={exportCapabilities.clip ? "success" : "neutral"}
              variant="soft"
            >
              视频 {exportCapabilities.clip ? "可用" : "不可用"}
            </Badge>
          </div>
        </div>
      </div>

      {detailSummary.notes.length > 0 ? (
        <div className={styles.notes}>
          <span className={styles.notesLabel}>备注</span>
          {detailSummary.notes.map((note) => (
            <p key={note} className={styles.noteItem}>
              {note}
            </p>
          ))}
        </div>
      ) : null}
    </section>
  );
}
