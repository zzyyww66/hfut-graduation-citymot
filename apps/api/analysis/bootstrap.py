from __future__ import annotations

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from apps.api.analysis.binding_service import (
    resolve_stream_analysis_binding,
    sync_stream_session_analysis_binding,
)
from apps.api.analysis.startup_orchestrator import orchestrate_startup_analysis
from apps.api.db.models import AnalysisJob, Camera, StreamSession


def _bind_bootstrap_failure(
    db: Session,
    *,
    stream_session: StreamSession,
    reason: str,
) -> StreamSession:
    sync_stream_session_analysis_binding(
        db,
        stream_session=stream_session,
        active_result_version_id=None,
        active_analysis_job_id=None,
        binding_source="bootstrap_failed",
        binding_status="video_only_degraded",
        failure_stage="bootstrap",
        failure_reason=reason,
    )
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
    analysis_binding = resolve_stream_analysis_binding(db, stream_session=stream_session)
    if (
        analysis_binding.analysis_state == "ready_with_overlay"
        and analysis_binding.active_result_version_id is not None
    ):
        return True
    if (
        analysis_binding.analysis_state != "starting_analysis"
        or analysis_binding.active_analysis_job_id is None
        or analysis_binding.active_result_version_id is None
    ):
        return False

    active_job = db.get(AnalysisJob, analysis_binding.active_analysis_job_id)
    return (
        active_job is not None
        and active_job.target_result_version_id == analysis_binding.active_result_version_id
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
        orchestrate_startup_analysis(
            db,
            camera=camera,
            stream_session=persisted_stream_session,
        )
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
            db,
            stream_session=persisted_stream_session,
            reason=str(exc),
        )
        db.add(persisted_stream_session)
        db.commit()
        db.refresh(persisted_stream_session)
        return persisted_stream_session


__all__ = ["bootstrap_stream_session_analysis"]
