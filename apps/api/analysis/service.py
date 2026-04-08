from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, asc, desc, exists, func, or_, select
from sqlalchemy.orm import Session

from apps.api.analysis.schemas import (
    AnalysisJobCreate,
    AnalysisJobRead,
    AnalysisJobRunRead,
    AnalysisResultVersionSummaryRead,
)
from apps.api.db.models import (
    AnalysisJob,
    AnalysisJobRun,
    AnalysisResultVersion,
    Camera,
    FrameResult,
    StreamAnalysisBinding,
    StreamSession,
)
from apps.api.recordings.service import list_recording_segments

AUTO_STARTUP_RESULT_VERSION_SLUG_MAX_LENGTH = 64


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


def find_reusable_active_monitoring_result_version(
    db: Session,
    *,
    camera_id: int,
) -> AnalysisResultVersion | None:
    frame_results_exist = exists(
        select(FrameResult.id).where(
            FrameResult.camera_id == camera_id,
            FrameResult.analysis_result_version_id == AnalysisResultVersion.id,
        )
    )
    active_ready_session_exists = exists(
        select(StreamSession.id).where(
            StreamSession.camera_id == camera_id,
            StreamSession.stopped_at.is_(None),
        )
        .outerjoin(
            StreamAnalysisBinding,
            StreamAnalysisBinding.stream_session_id == StreamSession.id,
        )
        .where(
            or_(
                and_(
                    StreamAnalysisBinding.stream_session_id.is_not(None),
                    StreamAnalysisBinding.active_result_version_id == AnalysisResultVersion.id,
                    StreamAnalysisBinding.binding_status == "ready_with_overlay",
                ),
                and_(
                    StreamAnalysisBinding.stream_session_id.is_(None),
                    StreamSession.active_result_version_id == AnalysisResultVersion.id,
                    StreamSession.analysis_state == "ready_with_overlay",
                ),
            )
        )
    )
    return db.scalar(
        select(AnalysisResultVersion)
        .where(
            AnalysisResultVersion.source_type == "realtime",
            AnalysisResultVersion.is_active.is_(True),
            frame_results_exist,
            active_ready_session_exists,
        )
        .order_by(desc(AnalysisResultVersion.created_at), desc(AnalysisResultVersion.id))
    )


def create_auto_startup_analysis_job(
    db: Session,
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
) -> AnalysisJobRead:
    requested_note = f"auto_startup:{stream_session_id}"
    existing_job = db.scalar(
        select(AnalysisJob)
        .where(
            AnalysisJob.primary_camera_id == camera_id,
            AnalysisJob.job_type == "auto_startup",
            AnalysisJob.requested_note == requested_note,
            AnalysisJob.status.in_(("queued", "processing")),
        )
        .order_by(desc(AnalysisJob.id))
    )
    if existing_job is not None:
        return _job_to_read(db, existing_job)

    attempt_number = (
        db.scalar(
            select(func.count(AnalysisJob.id)).where(
                AnalysisJob.primary_camera_id == camera_id,
                AnalysisJob.job_type == "auto_startup",
                AnalysisJob.requested_note == requested_note,
            )
        )
        or 0
    ) + 1
    anchor_at = datetime.now(UTC)
    target_version_slug = _build_auto_startup_result_version_slug(
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        attempt_number=attempt_number,
    )
    target_version_display_name = f"Realtime {camera_slug} session {stream_session_id}"
    if attempt_number > 1:
        target_version_display_name = f"{target_version_display_name} retry {attempt_number}"
    target_version = AnalysisResultVersion(
        slug=target_version_slug,
        source_type="realtime",
        display_name=target_version_display_name,
        is_active=True,
    )
    db.add(target_version)
    db.flush()

    job = AnalysisJob(
        requested_by_user_id=None,
        job_type="auto_startup",
        status="queued",
        primary_camera_id=camera_id,
        requested_camera_ids=[camera_id],
        requested_anchor_at=anchor_at,
        window_start=anchor_at,
        window_end=anchor_at + timedelta(seconds=1),
        base_result_version_id=None,
        target_result_version_id=target_version.id,
        requested_note=requested_note,
        progress_percent=0,
        failure_reason=None,
        failure_stage=None,
    )
    db.add(job)
    db.flush()
    return _job_to_read(db, job)


def _build_auto_startup_result_version_slug(
    *,
    camera_slug: str,
    stream_session_id: int,
    attempt_number: int,
) -> str:
    retry_suffix = f"-retry-{attempt_number}" if attempt_number > 1 else ""
    session_suffix = f"-session-{stream_session_id}{retry_suffix}"
    max_camera_slug_length = (
        AUTO_STARTUP_RESULT_VERSION_SLUG_MAX_LENGTH - len("realtime-") - len(session_suffix)
    )
    truncated_camera_slug = camera_slug[: max(max_camera_slug_length, 0)].rstrip("-")
    if not truncated_camera_slug:
        truncated_camera_slug = camera_slug[: max(max_camera_slug_length, 0)]
    if truncated_camera_slug:
        return f"realtime-{truncated_camera_slug}{session_suffix}"
    return f"realtime{session_suffix}"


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
