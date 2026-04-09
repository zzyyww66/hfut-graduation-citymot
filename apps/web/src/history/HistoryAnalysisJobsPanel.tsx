import { Link } from "react-router-dom";

import type { HistoryAnalysisJobSummary } from "./types";

type HistoryAnalysisJobsPanelProps = {
  controlsDisabled?: boolean;
  jobs: HistoryAnalysisJobSummary[];
  message?: string | null;
  onRun: () => void;
};

export function HistoryAnalysisJobsPanel({
  controlsDisabled = false,
  jobs,
  message = null,
  onRun,
}: HistoryAnalysisJobsPanelProps) {
  return (
    <section className="history-detail history-phase8-panel" data-testid="history-analysis-jobs-panel">
      <div className="history-detail__lead">
        <div>
          <p className="page__eyebrow">离线重分析</p>
          <h3 className="history-detail__title">平台管理任务</h3>
        </div>
      </div>

      <div className="history-detail__notes">
        <button
          className="session-button"
          disabled={controlsDisabled}
          onClick={onRun}
          type="button"
        >
          运行离线重分析
        </button>
        <p aria-live="polite" className="history-detail__note">
          {message ?? "基于当前选择排队执行基线离线重分析。"}
        </p>
      </div>

      {jobs.length === 0 ? (
        <div className="history-detail__notes">
          <p className="history-detail__note">暂无最近的离线重分析任务。</p>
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
