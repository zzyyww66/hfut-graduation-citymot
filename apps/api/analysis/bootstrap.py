from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.analysis.service import (
    create_auto_startup_analysis_job,
    find_reusable_active_monitoring_result_version,
)
from apps.api.db.models import AnalysisResultVersion, Camera, StreamSession
from apps.api.settings import FIXED_DEMO_CACHE_CAMERA_IDS, get_settings


def _resolve_fixed_demo_cache_result_version(
    db: Session,
    *,
    camera: Camera,
) -> AnalysisResultVersion | None:
    settings = get_settings()
    if not settings.demo_cache_enabled:
        return None
    if camera.slug not in FIXED_DEMO_CACHE_CAMERA_IDS:
        return None
    if camera.slug not in settings.demo_cache_camera_ids:
        return None
    return db.scalar(
        select(AnalysisResultVersion)
        .where(AnalysisResultVersion.slug == f"{camera.slug}-demo-cache")
        .order_by(AnalysisResultVersion.id.desc())
    )


def _bind_ready_result(
    *,
    stream_session: StreamSession,
    result_version: AnalysisResultVersion,
    origin: str,
) -> StreamSession:
    stream_session.analysis_state = "ready_with_overlay"
    stream_session.analysis_origin = origin
    stream_session.active_result_version_id = result_version.id
    stream_session.active_analysis_job_id = None
    stream_session.analysis_failure_stage = None
    stream_session.analysis_failure_reason = None
    return stream_session


def _bind_bootstrap_failure(
    *,
    stream_session: StreamSession,
    reason: str,
) -> StreamSession:
    stream_session.analysis_state = "video_only_degraded"
    stream_session.analysis_origin = "bootstrap_failed"
    stream_session.active_result_version_id = None
    stream_session.active_analysis_job_id = None
    stream_session.analysis_failure_stage = "bootstrap"
    stream_session.analysis_failure_reason = reason
    return stream_session


def bootstrap_stream_session_analysis(
    db: Session,
    *,
    camera: Camera,
    stream_session: StreamSession,
) -> StreamSession:
    stream_session_id = stream_session.id
    if (
        stream_session.analysis_state == "ready_with_overlay"
        and stream_session.active_result_version_id is not None
    ):
        db.refresh(stream_session)
        return stream_session

    try:
        fixed_cache = _resolve_fixed_demo_cache_result_version(db, camera=camera)
        if fixed_cache is not None:
            _bind_ready_result(
                stream_session=stream_session,
                result_version=fixed_cache,
                origin="demo_fixed_camera",
            )
        else:
            reusable_result = find_reusable_active_monitoring_result_version(db, camera_id=camera.id)
            if reusable_result is not None:
                _bind_ready_result(
                    stream_session=stream_session,
                    result_version=reusable_result,
                    origin="reused_realtime",
                )
            else:
                auto_job = create_auto_startup_analysis_job(
                    db,
                    camera_id=camera.id,
                    camera_slug=camera.slug,
                    stream_session_id=stream_session.id,
                )
                stream_session.analysis_state = "starting_analysis"
                stream_session.analysis_origin = "auto_startup"
                stream_session.active_result_version_id = auto_job.target_result_version.id
                stream_session.active_analysis_job_id = auto_job.id
                stream_session.analysis_failure_stage = None
                stream_session.analysis_failure_reason = None
        db.add(stream_session)
        db.commit()
        db.refresh(stream_session)
        return stream_session
    except Exception as exc:
        db.rollback()
        persisted_stream_session = db.get(StreamSession, stream_session_id)
        if persisted_stream_session is None:
            raise
        _bind_bootstrap_failure(
            stream_session=persisted_stream_session,
            reason=str(exc),
        )
        db.add(persisted_stream_session)
        db.commit()
        db.refresh(persisted_stream_session)
        return persisted_stream_session


__all__ = ["bootstrap_stream_session_analysis"]
