import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { getAnalysisJob } from "../history/historyApi";
import type { HistoryAnalysisJob } from "../history/types";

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
        if (!isCancelled) {
          setJob(response);
        }
      })
      .catch((requestError) => {
        if (!isCancelled) {
          setError(formatErrorMessage(requestError));
        }
      });

    return () => {
      isCancelled = true;
    };
  }, [accessToken, jobId]);

  if (error !== null) {
    return (
      <section className="page">
        <p>{error}</p>
      </section>
    );
  }

  if (job === null) {
    return (
      <section className="page">
        <p>正在加载分析任务...</p>
      </section>
    );
  }

  return (
    <section className="page history-analysis-job-detail">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 8 分析任务详情</p>
          <h2 className="page__title">分析任务 {job.id}</h2>
        </div>
        <span className="page__route">/history/jobs/{job.id}</span>
      </div>

      <div className="history-analysis-job-detail__grid">
        <section className="history-detail">
          <div className="history-detail__lead">
            <div>
              <p className="page__eyebrow">执行状态</p>
              <h3 className="history-detail__title">任务摘要</h3>
            </div>
          </div>

          <div className="history-detail__exports">
            <span className="history-detail__chip">{job.status}</span>
            <span className="history-detail__chip">{job.progress_percent}% 进度</span>
          </div>

          <dl className="history-detail__facts">
            <div>
              <dt>目标版本</dt>
              <dd>
                {job.target_result_version.display_name} ({job.target_result_version.slug})
              </dd>
            </div>
            <div>
              <dt>主摄像头</dt>
              <dd>摄像头 {job.primary_camera_id}</dd>
            </div>
            <div>
              <dt>锚点</dt>
              <dd>{job.anchor_at}</dd>
            </div>
            <div>
              <dt>窗口</dt>
              <dd>
                {job.window_start} 至 {job.window_end}
              </dd>
            </div>
            <div>
              <dt>失败阶段</dt>
              <dd>{job.failure_stage ?? "未记录失败阶段。"}</dd>
            </div>
            <div>
              <dt>完成时间</dt>
              <dd>{job.finished_at ?? "仍在运行"}</dd>
            </div>
          </dl>

          <div className="history-detail__notes">
            <p className="history-detail__notes-label">失败原因</p>
            <p className="history-detail__note">
              {job.failure_reason ?? "未记录失败信息。"}
            </p>
          </div>

          <div className="history-detail__notes">
            <p className="history-detail__notes-label">请求备注</p>
            <p className="history-detail__note">
              {job.requested_note ?? "未记录操作员备注。"}
            </p>
          </div>

          <div className="history-analysis-job-detail__actions">
            <Link className="history-phase8-panel__link" to={buildHistoryHref(job)}>
              在历史中打开
            </Link>
          </div>
        </section>

        <section className="history-detail">
          <div className="history-detail__lead">
            <div>
              <p className="page__eyebrow">运行尝试</p>
              <h3 className="history-detail__title">Worker 历史</h3>
            </div>
          </div>

          {job.runs.length === 0 ? (
            <div className="history-detail__notes">
              <p className="history-detail__note">暂无 Worker 尝试记录。</p>
            </div>
          ) : (
            <ul className="history-phase8-panel__list">
              {job.runs.map((run) => (
                <li className="history-phase8-panel__list-item" key={run.id}>
                  <div className="history-phase8-panel__list-copy">
                    <strong>尝试 {run.attempt_number}</strong>
                    <span className="history-detail__note">{run.worker_id}</span>
                    <span className="history-detail__note">
                      {run.started_at ?? "未知开始时间"} 至 {run.finished_at ?? "进行中"}
                    </span>
                    {run.failure_reason !== null ? (
                      <span className="history-detail__note">{run.failure_reason}</span>
                    ) : null}
                  </div>
                  <div className="history-phase8-panel__list-meta">
                    <span className="history-phase8-panel__badge history-phase8-panel__badge--state">
                      {run.status}
                    </span>
                    {run.failure_stage !== null ? (
                      <span className="history-phase8-panel__badge history-phase8-panel__badge--failure">
                        {run.failure_stage}
                      </span>
                    ) : null}
                    <span className="history-phase8-panel__badge">
                      {run.heartbeat_at ?? "无心跳"}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </section>
  );
}
