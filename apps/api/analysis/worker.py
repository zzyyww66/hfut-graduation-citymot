from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import logging

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from apps.api.analysis import runner as analysis_runner
from apps.api.db.models import AnalysisJob, AnalysisJobRun, AnalysisResultVersion, Camera
from apps.api.db.session import SessionLocal
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest, ResultTrackPointIngest
from apps.api.results.service import ingest_result_batch
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AnalysisJobLease:
    job_id: int
    run_id: int
    worker_id: str


def _ingest_reanalysis_batch(
    *,
    result_version_slug: str,
    camera_id: int,
    camera_slug: str,
    batch: analysis_runner.ReanalysisBatch,
) -> None:
    with SessionLocal() as ingest_db:
        ingest_result_batch(
            ingest_db,
            ResultIngestBatchCreate(
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=batch.stream_session_id,
                dataset_slug=batch.dataset_slug,
                dataset_started_at=batch.dataset_started_at,
                result_source_type="offline_reanalysis",
                result_version_slug=result_version_slug,
                batch_sequence=batch.batch_sequence,
                frames=[
                    ResultFrameIngest(
                        frame_index=frame.frame_index,
                        frame_timestamp_ms=frame.frame_timestamp_ms,
                        detections=frame.detections,
                        tracks=[ResultTrackIngest(**track) for track in frame.tracks],
                        track_points=[ResultTrackPointIngest(**point) for point in frame.track_points],
                        events=frame.events,
                    )
                    for frame in batch.frames
                ],
            ),
        )


def recover_stale_analysis_jobs(db: Session, *, now: datetime | None = None) -> int:
    resolved_now = now or datetime.now(UTC)
    heartbeat_cutoff = resolved_now - timedelta(seconds=get_settings().analysis_job_processing_stale_seconds)
    stale_runs = db.scalars(
        select(AnalysisJobRun)
        .join(AnalysisJob, AnalysisJobRun.analysis_job_id == AnalysisJob.id)
        .where(
            AnalysisJob.status == "processing",
            AnalysisJobRun.status == "processing",
            AnalysisJobRun.heartbeat_at.is_not(None),
            AnalysisJobRun.heartbeat_at < heartbeat_cutoff,
        )
    ).all()

    for run in stale_runs:
        job = db.get(AnalysisJob, run.analysis_job_id)
        if job is None:
            continue
        job.status = "queued"
        job.failure_reason = "Recovered stale worker lease"
        job.failure_stage = "worker_lease"
        job.updated_at = resolved_now
        run.status = "failed"
        run.failure_reason = "Worker heartbeat expired"
        run.failure_stage = "worker_lease"
        run.heartbeat_at = resolved_now
        run.finished_at = resolved_now

    db.commit()
    return len(stale_runs)


def _claim_next_analysis_job(db: Session, *, worker_id: str) -> AnalysisJobLease | None:
    job = db.scalar(
        select(AnalysisJob)
        .where(AnalysisJob.status == "queued")
        .order_by(AnalysisJob.created_at.asc(), AnalysisJob.id.asc())
    )
    if job is None:
        return None

    claimed_at = datetime.now(UTC)
    updated = db.execute(
        update(AnalysisJob)
        .where(AnalysisJob.id == job.id, AnalysisJob.status == "queued")
        .values(
            status="processing",
            started_at=job.started_at or claimed_at,
            updated_at=claimed_at,
            failure_reason=None,
            failure_stage=None,
        )
    )
    if not updated.rowcount:
        db.rollback()
        return None
    db.refresh(job)

    attempt_number = int(
        db.scalar(
            select(func.count(AnalysisJobRun.id)).where(AnalysisJobRun.analysis_job_id == job.id)
        )
        or 0
    ) + 1
    run = AnalysisJobRun(
        analysis_job_id=job.id,
        attempt_number=attempt_number,
        worker_id=worker_id,
        status="processing",
        heartbeat_at=claimed_at,
        started_at=claimed_at,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return AnalysisJobLease(job_id=job.id, run_id=run.id, worker_id=worker_id)


def _mark_job_terminal(
    db: Session,
    *,
    lease: AnalysisJobLease,
    status: str,
    failure_reason: str | None = None,
    failure_stage: str | None = None,
    activate_target_version: bool = False,
) -> None:
    finished_at = datetime.now(UTC)
    job = db.get(AnalysisJob, lease.job_id)
    run = db.get(AnalysisJobRun, lease.run_id)
    if job is None or run is None:
        return

    target_version = db.get(AnalysisResultVersion, job.target_result_version_id)
    if target_version is not None:
        target_version.is_active = activate_target_version

    job.status = status
    job.failure_reason = failure_reason
    job.failure_stage = failure_stage
    job.finished_at = finished_at
    job.updated_at = finished_at
    if status == "succeeded":
        job.progress_percent = 100

    run.status = status
    run.failure_reason = failure_reason
    run.failure_stage = failure_stage
    run.heartbeat_at = finished_at
    run.finished_at = finished_at
    db.commit()


def run_analysis_queue_once(*, worker_id: str) -> int:
    with SessionLocal() as db:
        recover_stale_analysis_jobs(db)
        lease = _claim_next_analysis_job(db, worker_id=worker_id)
        if lease is None:
            return 0

        job = db.get(AnalysisJob, lease.job_id)
        if job is None:
            return 0
        target_version = db.get(AnalysisResultVersion, job.target_result_version_id)
        if target_version is None:
            _mark_job_terminal(
                db,
                lease=lease,
                status="failed",
                failure_reason="Target result version does not exist",
                failure_stage="job_setup",
                activate_target_version=False,
            )
            return 1

        try:
            total_cameras = max(len(job.requested_camera_ids), 1)
            for index, camera_id in enumerate(job.requested_camera_ids, start=1):
                camera = db.get(Camera, camera_id)
                if camera is None:
                    raise RuntimeError(f"Camera {camera_id} does not exist")

                batches = analysis_runner.run_offline_reanalysis_job(
                    db=db,
                    camera_id=camera.id,
                    camera_slug=camera.slug,
                    stream_session_id=None,
                    window_start=job.window_start,
                    window_end=job.window_end,
                    target_result_version_id=job.target_result_version_id,
                )
                for batch in batches:
                    _ingest_reanalysis_batch(
                        result_version_slug=target_version.slug,
                        camera_id=camera.id,
                        camera_slug=camera.slug,
                        batch=batch,
                    )

                db.refresh(job)
                current_run = db.get(AnalysisJobRun, lease.run_id)
                job.progress_percent = int(index / total_cameras * 100)
                job.updated_at = datetime.now(UTC)
                if current_run is not None:
                    current_run.heartbeat_at = job.updated_at
                db.commit()

            _mark_job_terminal(
                db,
                lease=lease,
                status="succeeded",
                activate_target_version=True,
            )
        except Exception as error:  # pragma: no cover - exercised via tests and runtime logging path
            _mark_job_terminal(
                db,
                lease=lease,
                status="failed",
                failure_reason=str(error),
                failure_stage="tracker_execution",
                activate_target_version=False,
            )
            LOGGER.exception("Phase 8 analysis job %s failed", lease.job_id)
        return 1
