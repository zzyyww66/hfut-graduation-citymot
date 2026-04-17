import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type { TrackerOption } from "./historyApi";
import { getAvailableTrackers } from "./historyApi";
import type { HistoryAnalysisJobSummary } from "./types";

type HistoryAnalysisJobsPanelProps = {
  accessToken: string;
  controlsDisabled?: boolean;
  jobs: HistoryAnalysisJobSummary[];
  message?: string | null;
  onRun: (trackerType: string) => void;
};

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
    return () => { cancelled = true; };
  }, [accessToken]);

  return (
    <section className="history-detail history-phase8-panel" data-testid="history-analysis-jobs-panel">
      <div className="history-detail__lead">
        <h3 className="history-detail__title">重新分析</h3>
      </div>

      <div className="history-phase8-panel__form">
        <label className="history-phase8-panel__field">
          <span className="history-detail__notes-label">跟踪算法</span>
          <select
            className="history-phase8-panel__select"
            disabled={controlsDisabled}
            onChange={(event) => {
              setSelectedTracker(event.target.value);
            }}
            value={selectedTracker}
          >
            {trackers.map((t) => (
              <option key={t.key} value={t.key}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="history-detail__notes">
        <button
          className="session-button"
          disabled={controlsDisabled}
          onClick={() => {
            onRun(selectedTracker);
          }}
          type="button"
        >
          重新分析此片段
        </button>
        <p aria-live="polite" className="history-detail__note">
          {message ?? "使用所选算法对当前时间范围的录像重新运行检测与跟踪。"}
        </p>
      </div>

      {jobs.length === 0 ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">暂无分析任务。</p>
        </div>
      ) : (
        <ul className="history-phase8-panel__list">
          {jobs.map((job) => (
            <li className="history-phase8-panel__list-item" key={job.id}>
              <div className="history-phase8-panel__list-copy">
                <strong>{job.target_result_version_slug}</strong>
                <span className="history-detail__note">
                  摄像头 {job.primary_camera_id}
                </span>
                {job.failure_reason !== undefined && job.failure_reason !== null ? (
                  <span className="history-detail__note">{job.failure_reason}</span>
                ) : null}
                {job.failure_stage !== undefined && job.failure_stage !== null ? (
                  <span className="history-phase8-panel__badge history-phase8-panel__badge--failure">
                    {job.failure_stage}
                  </span>
                ) : null}
              </div>
              <div className="history-phase8-panel__list-meta">
                <span className="history-phase8-panel__badge history-phase8-panel__badge--state">
                  {job.status}
                </span>
                <span className="history-phase8-panel__badge">
                  {job.progress_percent}%
                </span>
                <Link className="history-phase8-panel__link" to={`/history/jobs/${job.id}`}>
                  查看任务 {job.id}
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
