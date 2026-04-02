from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from apps.api.analysis.schemas import (
    AnalysisJobCreate,
    AnalysisJobRead,
    AnalysisJobRunRead,
    AnalysisResultVersionSummaryRead,
)
from apps.api.db.models import AnalysisJob, AnalysisJobRun, AnalysisResultVersion, Camera
from apps.api.recordings.service import list_recording_segments


def _require_recording_coverage(
    db: Session,
    *,
    camera_ids: list[int],
    window_start: datetime,
    window_end: datetime,
) -> None:
    for camera_id in camera_ids:
        segments = list_recording_segments(
            db,
            camera_id=camera_id,
            start=window_start,
            end=window_end,
        )
        usable_segments = [
            segment
            for segment in segments
            if segment.status == "finalized" and segment.integrity_flag == "ok"
        ]
        if not usable_segments:
            raise ValueError(f"Camera {camera_id} has no finalized recording coverage in the requested window")


def create_analysis_job(db: Session, *, user_id: int, payload: AnalysisJobCreate) -> AnalysisJobRead:
    camera_ids = list(dict.fromkeys(payload.camera_ids))
    existing_camera_ids = set(db.scalars(select(Camera.id).where(Camera.id.in_(camera_ids))).all())
    missing_camera_ids = [camera_id for camera_id in camera_ids if camera_id not in existing_camera_ids]
    if missing_camera_ids:
        raise ValueError(f"Camera {missing_camera_ids[0]} does not exist")

    _require_recording_coverage(
        db,
        camera_ids=camera_ids,
        window_start=payload.window_start,
        window_end=payload.window_end,
    )

    version_slug = f"offline-reanalysis-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}"
    target_version = AnalysisResultVersion(
        slug=version_slug,
        source_type="offline_reanalysis",
        display_name=version_slug.replace("-", " ").title(),
        is_active=False,
    )
    db.add(target_version)
    db.flush()

    job = AnalysisJob(
        requested_by_user_id=user_id,
        job_type="offline_reanalysis",
        status="queued",
        primary_camera_id=payload.primary_camera_id,
        requested_camera_ids=camera_ids,
        requested_anchor_at=payload.anchor_at,
        window_start=payload.window_start,
        window_end=payload.window_end,
        base_result_version_id=payload.base_result_version_id,
        target_result_version_id=target_version.id,
        requested_note=payload.requested_note,
        progress_percent=0,
        failure_reason=None,
        failure_stage=None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return _job_to_read(db, job)


def list_analysis_jobs(db: Session, *, user_id: int, limit: int = 20) -> list[AnalysisJobRead]:
    jobs = db.scalars(
        select(AnalysisJob)
        .where(AnalysisJob.requested_by_user_id == user_id)
        .order_by(desc(AnalysisJob.created_at), desc(AnalysisJob.id))
        .limit(limit)
    ).all()
    return [_job_to_read(db, job) for job in jobs]


def get_analysis_job(db: Session, *, job_id: int, user_id: int) -> AnalysisJobRead:
    job = db.get(AnalysisJob, job_id)
    if job is None or job.requested_by_user_id != user_id:
        raise ValueError("Analysis job not found")
    return _job_to_read(db, job)


def _job_to_read(db: Session, job: AnalysisJob) -> AnalysisJobRead:
    version = db.get(AnalysisResultVersion, job.target_result_version_id)
    if version is None:
        raise ValueError(f"Target result version for analysis job {job.id} does not exist")

    runs = db.scalars(
        select(AnalysisJobRun)
        .where(AnalysisJobRun.analysis_job_id == job.id)
        .order_by(asc(AnalysisJobRun.attempt_number), asc(AnalysisJobRun.id))
    ).all()
    return AnalysisJobRead(
        id=job.id,
        job_type=job.job_type,
        status=job.status,
        primary_camera_id=job.primary_camera_id,
        camera_ids=list(job.requested_camera_ids),
        anchor_at=job.requested_anchor_at,
        window_start=job.window_start,
        window_end=job.window_end,
        progress_percent=job.progress_percent,
        failure_reason=job.failure_reason,
        failure_stage=job.failure_stage,
        requested_note=job.requested_note,
        base_result_version_id=job.base_result_version_id,
        target_result_version=AnalysisResultVersionSummaryRead(
            id=version.id,
            slug=version.slug,
            source_type=version.source_type,
            display_name=version.display_name,
        ),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        runs=[
            AnalysisJobRunRead(
                id=run.id,
                attempt_number=run.attempt_number,
                worker_id=run.worker_id,
                status=run.status,
                heartbeat_at=run.heartbeat_at,
                failure_reason=run.failure_reason,
                failure_stage=run.failure_stage,
                started_at=run.started_at,
                finished_at=run.finished_at,
            )
            for run in runs
        ],
    )
