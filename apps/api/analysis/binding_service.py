from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from sqlalchemy import inspect, select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from apps.api.db.models.analysis_binding import StreamAnalysisBinding
from apps.api.db.models.devices import StreamSession

_BINDING_TABLE_AVAILABLE_CACHE_KEY = "stream_analysis_bindings_available"


@dataclass(frozen=True, slots=True)
class ResolvedStreamAnalysisBinding:
    stream_session_id: int
    analysis_state: str
    analysis_origin: str | None
    active_result_version_id: int | None
    active_analysis_job_id: int | None
    analysis_failure_stage: str | None
    analysis_failure_reason: str | None
    sourced_from_binding: bool


def _binding_table_available(db: Session) -> bool:
    cached = db.info.get(_BINDING_TABLE_AVAILABLE_CACHE_KEY)
    if isinstance(cached, bool):
        return cached

    bind = db.get_bind()
    if bind is None:
        db.info[_BINDING_TABLE_AVAILABLE_CACHE_KEY] = False
        return False

    available = inspect(bind).has_table("stream_analysis_bindings")
    db.info[_BINDING_TABLE_AVAILABLE_CACHE_KEY] = available
    return available


def _is_missing_binding_storage_error(error: Exception) -> bool:
    message = str(error).lower()
    return "stream_analysis_bindings" in message and (
        "no such table" in message or "does not exist" in message
    )


def get_active_analysis_binding(
    db: Session,
    stream_session_id: int,
) -> StreamAnalysisBinding | None:
    if not _binding_table_available(db):
        return None
    try:
        return db.get(StreamAnalysisBinding, stream_session_id)
    except (OperationalError, ProgrammingError) as error:
        if not _is_missing_binding_storage_error(error):
            raise
        db.rollback()
        db.info[_BINDING_TABLE_AVAILABLE_CACHE_KEY] = False
        return None


def upsert_stream_analysis_binding(
    db: Session,
    *,
    stream_session_id: int,
    active_result_version_id: int | None,
    active_analysis_job_id: int | None,
    binding_source: str | None,
    binding_status: str,
    failure_stage: str | None,
    failure_reason: str | None,
) -> StreamAnalysisBinding | None:
    if not _binding_table_available(db):
        return None

    binding = get_active_analysis_binding(db, stream_session_id)
    if binding is None:
        binding = StreamAnalysisBinding(stream_session_id=stream_session_id)

    binding.active_result_version_id = active_result_version_id
    binding.active_analysis_job_id = active_analysis_job_id
    binding.binding_source = binding_source
    binding.binding_status = binding_status
    binding.failure_stage = failure_stage
    binding.failure_reason = failure_reason
    db.add(binding)
    return binding


def sync_stream_session_analysis_binding(
    db: Session,
    *,
    stream_session: StreamSession,
    active_result_version_id: int | None,
    active_analysis_job_id: int | None,
    binding_source: str | None,
    binding_status: str,
    failure_stage: str | None,
    failure_reason: str | None,
) -> StreamAnalysisBinding:
    stream_session.analysis_state = binding_status
    stream_session.analysis_origin = binding_source
    stream_session.active_result_version_id = active_result_version_id
    stream_session.active_analysis_job_id = active_analysis_job_id
    stream_session.analysis_failure_stage = failure_stage
    stream_session.analysis_failure_reason = failure_reason
    db.add(stream_session)
    return upsert_stream_analysis_binding(
        db,
        stream_session_id=int(stream_session.id),
        active_result_version_id=active_result_version_id,
        active_analysis_job_id=active_analysis_job_id,
        binding_source=binding_source,
        binding_status=binding_status,
        failure_stage=failure_stage,
        failure_reason=failure_reason,
    )


def resolve_stream_analysis_binding(
    db: Session,
    *,
    stream_session: StreamSession,
) -> ResolvedStreamAnalysisBinding:
    binding = get_active_analysis_binding(db, int(stream_session.id))
    if binding is not None:
        return ResolvedStreamAnalysisBinding(
            stream_session_id=int(stream_session.id),
            analysis_state=binding.binding_status,
            analysis_origin=binding.binding_source,
            active_result_version_id=binding.active_result_version_id,
            active_analysis_job_id=binding.active_analysis_job_id,
            analysis_failure_stage=binding.failure_stage,
            analysis_failure_reason=binding.failure_reason,
            sourced_from_binding=True,
        )

    return ResolvedStreamAnalysisBinding(
        stream_session_id=int(stream_session.id),
        analysis_state=stream_session.analysis_state,
        analysis_origin=stream_session.analysis_origin,
        active_result_version_id=stream_session.active_result_version_id,
        active_analysis_job_id=stream_session.active_analysis_job_id,
        analysis_failure_stage=stream_session.analysis_failure_stage,
        analysis_failure_reason=stream_session.analysis_failure_reason,
        sourced_from_binding=False,
    )


def resolve_stream_analysis_bindings(
    db: Session,
    *,
    stream_sessions: Iterable[StreamSession],
) -> dict[int, ResolvedStreamAnalysisBinding]:
    sessions = list(stream_sessions)
    if not sessions:
        return {}

    bindings_by_session_id: dict[int, StreamAnalysisBinding] = {}
    if _binding_table_available(db):
        session_ids = [int(stream_session.id) for stream_session in sessions]
        for binding in db.scalars(
            select(StreamAnalysisBinding).where(StreamAnalysisBinding.stream_session_id.in_(session_ids))
        ):
            bindings_by_session_id[int(binding.stream_session_id)] = binding

    resolved: dict[int, ResolvedStreamAnalysisBinding] = {}
    for stream_session in sessions:
        stream_session_id = int(stream_session.id)
        binding = bindings_by_session_id.get(stream_session_id)
        if binding is not None:
            resolved[stream_session_id] = ResolvedStreamAnalysisBinding(
                stream_session_id=stream_session_id,
                analysis_state=binding.binding_status,
                analysis_origin=binding.binding_source,
                active_result_version_id=binding.active_result_version_id,
                active_analysis_job_id=binding.active_analysis_job_id,
                analysis_failure_stage=binding.failure_stage,
                analysis_failure_reason=binding.failure_reason,
                sourced_from_binding=True,
            )
            continue

        resolved[stream_session_id] = ResolvedStreamAnalysisBinding(
            stream_session_id=stream_session_id,
            analysis_state=stream_session.analysis_state,
            analysis_origin=stream_session.analysis_origin,
            active_result_version_id=stream_session.active_result_version_id,
            active_analysis_job_id=stream_session.active_analysis_job_id,
            analysis_failure_stage=stream_session.analysis_failure_stage,
            analysis_failure_reason=stream_session.analysis_failure_reason,
            sourced_from_binding=False,
        )

    return resolved


def resolve_active_result_version_id_for_session(
    db: Session,
    *,
    stream_session: StreamSession,
) -> int | None:
    return resolve_stream_analysis_binding(
        db,
        stream_session=stream_session,
    ).active_result_version_id


__all__ = [
    "ResolvedStreamAnalysisBinding",
    "get_active_analysis_binding",
    "resolve_active_result_version_id_for_session",
    "resolve_stream_analysis_bindings",
    "resolve_stream_analysis_binding",
    "sync_stream_session_analysis_binding",
    "upsert_stream_analysis_binding",
]
