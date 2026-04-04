from __future__ import annotations

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from apps.api.analysis.demo_cache import canonical_demo_cache_slug, validate_demo_cache_package
from apps.api.analysis.service import (
    create_auto_startup_analysis_job,
    find_reusable_active_monitoring_result_version,
)
from apps.api.db.models import AnalysisJob, AnalysisResultVersion, Camera, StreamSession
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
    candidate = db.scalar(
        select(AnalysisResultVersion)
        .where(
            AnalysisResultVersion.slug == canonical_demo_cache_slug(camera.slug),
        )
        .order_by(AnalysisResultVersion.id.desc())
    )
    if candidate is None:
        return None
    package = validate_demo_cache_package(
        db,
        camera_id=camera.id,
        camera_slug=camera.slug,
        result_version_id=candidate.id,
    )
    if package is None:
        return None
    return candidate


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


def _supports_row_locking(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name not in {"sqlite"}


def _select_stream_session_for_bootstrap(stream_session_id: int, db: Session):
    statement = select(StreamSession).where(StreamSession.id == stream_session_id)
    if _supports_row_locking(db):
        statement = statement.with_for_update()
    return statement


def _load_stream_session_for_bootstrap(
    db: Session,
    *,
    stream_session_id: int,
) -> tuple[StreamSession | None, bool]:
    transaction_started_here = not db.in_transaction()
    statement = _select_stream_session_for_bootstrap(stream_session_id, db).execution_options(
        populate_existing=True
    )
    return db.scalar(statement), transaction_started_here


def _release_bootstrap_noop_transaction(
    db: Session,
    *,
    transaction_started_here: bool,
) -> None:
    if transaction_started_here and db.in_transaction():
        db.rollback()


def _has_valid_bound_analysis_state(db: Session, *, stream_session: StreamSession) -> bool:
    if (
        stream_session.analysis_state == "ready_with_overlay"
        and stream_session.active_result_version_id is not None
    ):
        return True
    if (
        stream_session.analysis_state != "starting_analysis"
        or stream_session.active_analysis_job_id is None
        or stream_session.active_result_version_id is None
    ):
        return False

    active_job = db.get(AnalysisJob, stream_session.active_analysis_job_id)
    return (
        active_job is not None
        and active_job.target_result_version_id == stream_session.active_result_version_id
        and active_job.status in {"queued", "processing"}
    )


def bootstrap_stream_session_analysis(
    db: Session,
    *,
    camera: Camera,
    stream_session: StreamSession,
) -> StreamSession:
    stream_session_identity = inspect(stream_session).identity
    if stream_session_identity is None:
        raise ValueError("Stream session identity is not available for bootstrap")
    stream_session_id = int(stream_session_identity[0])
    persisted_stream_session, transaction_started_here = _load_stream_session_for_bootstrap(
        db,
        stream_session_id=stream_session_id,
    )
    if persisted_stream_session is None:
        raise ValueError(f"Stream session {stream_session_id} does not exist")
    if _has_valid_bound_analysis_state(db, stream_session=persisted_stream_session):
        _release_bootstrap_noop_transaction(
            db,
            transaction_started_here=transaction_started_here,
        )
        return persisted_stream_session

    try:
        fixed_cache = _resolve_fixed_demo_cache_result_version(db, camera=camera)
        if fixed_cache is not None:
            _bind_ready_result(
                stream_session=persisted_stream_session,
                result_version=fixed_cache,
                origin="demo_fixed_camera",
            )
        else:
            reusable_result = find_reusable_active_monitoring_result_version(db, camera_id=camera.id)
            if reusable_result is not None:
                _bind_ready_result(
                    stream_session=persisted_stream_session,
                    result_version=reusable_result,
                    origin="reused_realtime",
                )
            else:
                auto_job = create_auto_startup_analysis_job(
                    db,
                    camera_id=camera.id,
                    camera_slug=camera.slug,
                    stream_session_id=stream_session_id,
                )
                persisted_stream_session.analysis_state = "starting_analysis"
                persisted_stream_session.analysis_origin = "auto_startup"
                persisted_stream_session.active_result_version_id = auto_job.target_result_version.id
                persisted_stream_session.active_analysis_job_id = auto_job.id
                persisted_stream_session.analysis_failure_stage = None
                persisted_stream_session.analysis_failure_reason = None
        db.add(persisted_stream_session)
        db.commit()
        db.refresh(persisted_stream_session)
        return persisted_stream_session
    except Exception as exc:
        db.rollback()
        persisted_stream_session, transaction_started_here = _load_stream_session_for_bootstrap(
            db,
            stream_session_id=stream_session_id,
        )
        if persisted_stream_session is None:
            raise
        if _has_valid_bound_analysis_state(db, stream_session=persisted_stream_session):
            _release_bootstrap_noop_transaction(
                db,
                transaction_started_here=transaction_started_here,
            )
            return persisted_stream_session
        _bind_bootstrap_failure(
            stream_session=persisted_stream_session,
            reason=str(exc),
        )
        db.add(persisted_stream_session)
        db.commit()
        db.refresh(persisted_stream_session)
        return persisted_stream_session


__all__ = ["bootstrap_stream_session_analysis"]
