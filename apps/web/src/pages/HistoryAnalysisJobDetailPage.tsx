import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { getAnalysisJob } from "../history/historyApi";
import type { HistoryAnalysisJob } from "../history/types";

type HistoryAnalysisJobDetailPageProps = {
  accessToken: string;
};

function formatErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Failed to load analysis job.";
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
      setError("Invalid analysis job id.");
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
        <p>Loading analysis job...</p>
      </section>
    );
  }

  return (
    <section className="page history-analysis-job-detail">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">Phase 8 analysis job detail</p>
          <h2 className="page__title">Analysis job {job.id}</h2>
        </div>
        <span className="page__route">/history/jobs/{job.id}</span>
      </div>

      <div className="history-analysis-job-detail__grid">
        <section className="history-detail">
          <div className="history-detail__lead">
            <div>
              <p className="page__eyebrow">Execution state</p>
              <h3 className="history-detail__title">Job summary</h3>
            </div>
          </div>

          <div className="history-detail__exports">
            <span className="history-detail__chip">{job.status}</span>
            <span className="history-detail__chip">{job.progress_percent}% progress</span>
          </div>

          <dl className="history-detail__facts">
            <div>
              <dt>Target version</dt>
              <dd>
                {job.target_result_version.display_name} ({job.target_result_version.slug})
              </dd>
            </div>
            <div>
              <dt>Primary camera</dt>
              <dd>Camera {job.primary_camera_id}</dd>
            </div>
            <div>
              <dt>Anchor</dt>
              <dd>{job.anchor_at}</dd>
            </div>
            <div>
              <dt>Window</dt>
              <dd>
                {job.window_start} to {job.window_end}
              </dd>
            </div>
            <div>
              <dt>Failure stage</dt>
              <dd>{job.failure_stage ?? "No failure stage recorded."}</dd>
            </div>
            <div>
              <dt>Finished</dt>
              <dd>{job.finished_at ?? "Still running"}</dd>
            </div>
          </dl>

          <div className="history-detail__notes">
            <p className="history-detail__notes-label">Failure reason</p>
            <p className="history-detail__note">
              {job.failure_reason ?? "No failure recorded."}
            </p>
          </div>

          <div className="history-detail__notes">
            <p className="history-detail__notes-label">Requested note</p>
            <p className="history-detail__note">
              {job.requested_note ?? "No operator note recorded."}
            </p>
          </div>

          <div className="history-analysis-job-detail__actions">
            <Link className="history-phase8-panel__link" to={buildHistoryHref(job)}>
              Open in history
            </Link>
          </div>
        </section>

        <section className="history-detail">
          <div className="history-detail__lead">
            <div>
              <p className="page__eyebrow">Run attempts</p>
              <h3 className="history-detail__title">Worker history</h3>
            </div>
          </div>

          {job.runs.length === 0 ? (
            <div className="history-detail__notes">
              <p className="history-detail__note">No worker attempts recorded.</p>
            </div>
          ) : (
            <ul className="history-phase8-panel__list">
              {job.runs.map((run) => (
                <li className="history-phase8-panel__list-item" key={run.id}>
                  <div className="history-phase8-panel__list-copy">
                    <strong>Attempt {run.attempt_number}</strong>
                    <span className="history-detail__note">{run.worker_id}</span>
                    <span className="history-detail__note">
                      {run.started_at ?? "Unknown start"} to {run.finished_at ?? "in progress"}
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
                      {run.heartbeat_at ?? "No heartbeat"}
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
