from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import logging
import threading

from sqlalchemy import desc, func, select, update
from sqlalchemy.orm import Session

from apps.api.analysis import runner as analysis_runner
from apps.api.analysis.binding_service import (
    resolve_stream_analysis_binding,
    sync_stream_session_analysis_binding,
)
from apps.api.analysis.demo_cache import publish_auto_startup_demo_cache
from apps.api.db.models import (
    AnalysisJob,
    AnalysisJobRun,
    AnalysisResultVersion,
    Camera,
    FrameResult,
    RegionRule,
    ResultIngestBatch,
    StreamAnalysisBinding,
    StreamSession,
    TrackEvent,
    TrackObservation,
    TrackPoint,
)
from apps.api.events import OPERATIONAL_EVENT_TYPES
from apps.api.events.service import clear_evaluator_cache as _clear_event_evaluator_cache
from apps.api.events.service import is_auto_behavior_rule
from apps.api.db.session import SessionLocal
from apps.api.realtime.notifier import publish_realtime_dashboard_refreshes
from apps.api.results.schemas import ResultFrameIngest, ResultIngestBatchCreate, ResultTrackIngest, ResultTrackPointIngest
from apps.api.results.service import ResultIngestConflictError, ingest_result_batch
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


@dataclass
class AnalysisJobLease:
    job_id: int
    run_id: int
    worker_id: str
    claim_token: datetime
    current_token: datetime = field(init=False)
    lost: bool = field(default=False, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        normalized = _normalize_utc(self.claim_token)
        self.claim_token = normalized
        self.current_token = normalized

    def snapshot_token(self) -> datetime:
        with self._lock:
            return self.current_token

    def advance(self, token: datetime) -> None:
        with self._lock:
            self.current_token = _normalize_utc(token)

    def mark_lost(self) -> None:
        with self._lock:
            self.lost = True

    def is_lost(self) -> bool:
        with self._lock:
            return self.lost

    @contextlib.contextmanager
    def synchronized(self):
        with self._lock:
            yield


class AnalysisResultIngestError(RuntimeError):
    pass


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _next_lease_token(*, previous_token: datetime | None = None) -> datetime:
    candidate = datetime.now(UTC)
    if previous_token is None:
        return candidate
    normalized_previous = _normalize_utc(previous_token)
    if candidate <= normalized_previous:
        return normalized_previous + timedelta(microseconds=1)
    return candidate


def _ingest_reanalysis_batch(
    *,
    result_source_type: str,
    result_version_slug: str,
    rebind_live_realtime_overlay: bool = True,
    camera_id: int,
    camera_slug: str,
    batch: analysis_runner.ReanalysisBatch,
) -> None:
    try:
        with SessionLocal() as ingest_db:
            ingest_result_batch(
                ingest_db,
                ResultIngestBatchCreate(
                    camera_id=camera_id,
                    camera_slug=camera_slug,
                    stream_session_id=batch.stream_session_id,
                    dataset_slug=batch.dataset_slug,
                    dataset_started_at=batch.dataset_started_at,
                    result_source_type=result_source_type,
                    result_version_slug=result_version_slug,
                    rebind_live_realtime_overlay=rebind_live_realtime_overlay,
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
    except Exception as error:
        raise AnalysisResultIngestError(str(error)) from error


def _resolve_history_stream_session_id(
    *,
    db: Session,
    camera_id: int,
    camera_slug: str,
    window_start: datetime,
    window_end: datetime,
) -> int:
    provider = analysis_runner.get_history_media_provider()
    resolver = getattr(provider, "resolve_window_stream_session_id", None)
    try:
        if callable(resolver):
            resolved_stream_session_id = resolver(
                db,
                camera_id=camera_id,
                stream_session_id=None,
                window_start=window_start,
                window_end=window_end,
            )
        else:
            provider_state = provider.materialize_window(
                db,
                camera_id=camera_id,
                camera_slug=camera_slug,
                stream_session_id=None,
                window_start=window_start,
                window_end=window_end,
            )
            resolved_stream_session_id = provider_state.stream_session_id
    except analysis_runner.OfflineReanalysisRunnerError:
        raise
    except Exception as error:
        raise analysis_runner.RunnerPreparationError(
            f"Failed to resolve historical stream session for camera {camera_id}: {error}"
        ) from error

    if resolved_stream_session_id is None:
        raise analysis_runner.RunnerPreparationError(
            f"History media provider did not resolve a stream session for camera {camera_id}"
        )
    return int(resolved_stream_session_id)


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

    recovered_count = 0
    for run in stale_runs:
        if run.heartbeat_at is None:
            continue
        recovered_at = _next_lease_token(previous_token=run.heartbeat_at)
        updated_run = db.execute(
            update(AnalysisJobRun)
            .where(
                AnalysisJobRun.id == run.id,
                AnalysisJobRun.status == "processing",
                AnalysisJobRun.heartbeat_at == run.heartbeat_at,
            )
            .values(
                status="failed",
                failure_reason="Worker heartbeat expired",
                failure_stage="worker_lease",
                heartbeat_at=recovered_at,
                finished_at=recovered_at,
            )
        )
        if not updated_run.rowcount:
            continue

        updated_job = db.execute(
            update(AnalysisJob)
            .where(
                AnalysisJob.id == run.analysis_job_id,
                AnalysisJob.status == "processing",
            )
            .values(
                status="queued",
                failure_reason="Recovered stale worker lease",
                failure_stage="worker_lease",
                updated_at=recovered_at,
            )
        )
        if updated_job.rowcount:
            recovered_count += 1

    db.commit()
    return recovered_count


def _claim_next_analysis_job(db: Session, *, worker_id: str) -> AnalysisJobLease | None:
    job = db.scalar(
        select(AnalysisJob)
        .where(AnalysisJob.status == "queued")
        .order_by(AnalysisJob.created_at.asc(), AnalysisJob.id.asc())
    )
    if job is None:
        return None

    claimed_at = _next_lease_token(previous_token=None)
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
    return AnalysisJobLease(job_id=job.id, run_id=run.id, worker_id=worker_id, claim_token=claimed_at)


def _refresh_processing_job_lease(*, lease: AnalysisJobLease) -> bool:
    with SessionLocal() as heartbeat_db:
        with lease.synchronized():
            if lease.lost:
                return False
            expected_token = lease.current_token
            refreshed_at = _next_lease_token(previous_token=expected_token)
            updated_job = heartbeat_db.execute(
                update(AnalysisJob)
                .where(
                    AnalysisJob.id == lease.job_id,
                    AnalysisJob.status == "processing",
                    AnalysisJob.updated_at == expected_token,
                )
                .values(updated_at=refreshed_at)
            )
            if not updated_job.rowcount:
                heartbeat_db.rollback()
                lease.lost = True
                return False
            heartbeat_db.execute(
                update(AnalysisJobRun)
                .where(
                    AnalysisJobRun.id == lease.run_id,
                    AnalysisJobRun.status == "processing",
                )
                .values(heartbeat_at=refreshed_at)
            )
            heartbeat_db.commit()
            lease.current_token = _normalize_utc(refreshed_at)
            return True


def _analysis_lease_heartbeat_interval_seconds() -> float:
    return max(get_settings().analysis_job_lease_seconds / 3.0, 1.0)


def _parse_tracker_type(job: AnalysisJob) -> str | None:
    requested_note = (job.requested_note or "").strip()
    prefix = "tracker:"
    if not requested_note.startswith(prefix):
        return None
    return requested_note[len(prefix) :].strip() or None


def _auto_startup_stream_session_id(job: AnalysisJob) -> int | None:
    requested_note = (job.requested_note or "").strip()
    prefix = "auto_startup:"
    if not requested_note.startswith(prefix):
        return None
    session_id_text = requested_note[len(prefix) :]
    if not session_id_text:
        return None
    try:
        return int(session_id_text)
    except ValueError:
        return None


def _resolve_auto_startup_stream_session(db: Session, *, job: AnalysisJob) -> StreamSession | None:
    if job.job_type != "auto_startup":
        return None

    stream_session = db.scalar(
        select(StreamSession)
        .join(
            StreamAnalysisBinding,
            StreamAnalysisBinding.stream_session_id == StreamSession.id,
        )
        .where(
            StreamAnalysisBinding.active_analysis_job_id == job.id,
            StreamSession.camera_id == job.primary_camera_id,
        )
        .order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    )
    if stream_session is not None:
        return stream_session

    stream_session = db.scalar(
        select(StreamSession)
        .where(
            StreamSession.active_analysis_job_id == job.id,
            StreamSession.camera_id == job.primary_camera_id,
        )
        .order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    )
    if stream_session is not None:
        return stream_session

    stream_session_id = _auto_startup_stream_session_id(job)
    if stream_session_id is None:
        return None

    stream_session = db.get(StreamSession, stream_session_id)
    if stream_session is None or stream_session.camera_id != job.primary_camera_id:
        return None
    return stream_session


def _apply_auto_startup_terminal_session_state(
    db: Session,
    *,
    job: AnalysisJob,
    status: str,
    failure_reason: str | None,
    failure_stage: str | None,
) -> int | None:
    stream_session = _resolve_auto_startup_stream_session(db, job=job)
    if stream_session is None:
        return None

    analysis_binding = resolve_stream_analysis_binding(db, stream_session=stream_session)

    preserve_live_realtime_overlay = (
        status != "succeeded"
        and analysis_binding.analysis_state == "ready_with_overlay"
        and analysis_binding.analysis_origin == "realtime"
        and analysis_binding.active_result_version_id is not None
        and db.scalar(
            select(FrameResult.id)
            .where(
                FrameResult.stream_session_id == stream_session.id,
                FrameResult.analysis_result_version_id == analysis_binding.active_result_version_id,
            )
            .limit(1)
        )
        is not None
    )
    if preserve_live_realtime_overlay:
        sync_stream_session_analysis_binding(
            db,
            stream_session=stream_session,
            active_result_version_id=analysis_binding.active_result_version_id,
            active_analysis_job_id=None,
            binding_source=analysis_binding.analysis_origin,
            binding_status=analysis_binding.analysis_state,
            failure_stage=None,
            failure_reason=None,
        )
        return int(stream_session.camera_id)

    if status == "succeeded":
        binding_status = "ready_with_overlay"
        resolved_failure_stage = None
        resolved_failure_reason = None
    else:
        binding_status = "video_only_degraded"
        resolved_failure_stage = failure_stage
        resolved_failure_reason = failure_reason

    sync_stream_session_analysis_binding(
        db,
        stream_session=stream_session,
        active_result_version_id=job.target_result_version_id,
        active_analysis_job_id=None,
        binding_source="auto_startup",
        binding_status=binding_status,
        failure_stage=resolved_failure_stage,
        failure_reason=resolved_failure_reason,
    )
    return int(stream_session.camera_id)


def _run_analysis_job_heartbeat(*, lease: AnalysisJobLease, stop_event: threading.Event) -> None:
    interval_seconds = _analysis_lease_heartbeat_interval_seconds()
    while not stop_event.wait(interval_seconds):
        try:
            refreshed = _refresh_processing_job_lease(lease=lease)
        except Exception:  # pragma: no cover - defensive logging path
            LOGGER.exception("Failed to refresh analysis lease heartbeat for job %s", lease.job_id)
            continue
        if not refreshed:
            return


@contextlib.contextmanager
def _analysis_job_heartbeat(*, lease: AnalysisJobLease):
    stop_event = threading.Event()
    heartbeat_thread = threading.Thread(
        target=_run_analysis_job_heartbeat,
        kwargs={"lease": lease, "stop_event": stop_event},
        daemon=True,
        name=f"analysis-job-heartbeat-{lease.job_id}",
    )
    heartbeat_thread.start()
    try:
        yield
    finally:
        stop_event.set()
        join_timeout = max(1.0, _analysis_lease_heartbeat_interval_seconds() * 2.0)
        heartbeat_thread.join(timeout=join_timeout)
        if heartbeat_thread.is_alive():  # pragma: no cover - defensive logging path
            LOGGER.warning("Analysis heartbeat thread did not stop cleanly for job %s", lease.job_id)


def _update_job_progress(*, lease: AnalysisJobLease, progress_percent: int) -> bool:
    with SessionLocal() as progress_db:
        with lease.synchronized():
            if lease.lost:
                return False
            expected_token = lease.current_token
            refreshed_at = _next_lease_token(previous_token=expected_token)
            updated_job = progress_db.execute(
                update(AnalysisJob)
                .where(
                    AnalysisJob.id == lease.job_id,
                    AnalysisJob.status == "processing",
                    AnalysisJob.updated_at == expected_token,
                )
                .values(
                    progress_percent=progress_percent,
                    updated_at=refreshed_at,
                )
            )
            if not updated_job.rowcount:
                progress_db.rollback()
                lease.lost = True
                return False
            progress_db.execute(
                update(AnalysisJobRun)
                .where(
                    AnalysisJobRun.id == lease.run_id,
                    AnalysisJobRun.status == "processing",
                )
                .values(heartbeat_at=refreshed_at)
            )
            progress_db.commit()
            lease.current_token = _normalize_utc(refreshed_at)
            return True


def _materialize_auto_startup_demo_cache(*, job_id: int) -> bool:
    with SessionLocal() as demo_cache_db:
        return publish_auto_startup_demo_cache(demo_cache_db, job_id=job_id)


def _resolve_demo_reanalysis_source_version(
    db: Session,
    *,
    job: AnalysisJob,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
) -> int | None:
    if job.base_result_version_id is not None:
        has_frames = db.scalar(
            select(FrameResult.id)
            .where(
                FrameResult.analysis_result_version_id == job.base_result_version_id,
                FrameResult.camera_id == camera_id,
                FrameResult.absolute_timestamp >= window_start,
                FrameResult.absolute_timestamp < window_end,
            )
            .limit(1)
        )
        if has_frames is not None:
            return int(job.base_result_version_id)

    version = db.scalar(
        select(AnalysisResultVersion)
        .join(FrameResult, FrameResult.analysis_result_version_id == AnalysisResultVersion.id)
        .where(
            AnalysisResultVersion.is_active.is_(True),
            FrameResult.camera_id == camera_id,
            FrameResult.absolute_timestamp >= window_start,
            FrameResult.absolute_timestamp < window_end,
        )
        .order_by(desc(AnalysisResultVersion.created_at), desc(AnalysisResultVersion.id))
        .limit(1)
    )
    return None if version is None else int(version.id)


def _copy_demo_reanalysis_rows(
    db: Session,
    *,
    camera_id: int,
    source_result_version_id: int,
    target_result_version_id: int,
    window_start: datetime,
    window_end: datetime,
) -> int:
    frames = db.scalars(
        select(FrameResult)
        .where(
            FrameResult.analysis_result_version_id == source_result_version_id,
            FrameResult.camera_id == camera_id,
            FrameResult.absolute_timestamp >= window_start,
            FrameResult.absolute_timestamp < window_end,
        )
        .order_by(FrameResult.stream_session_id, FrameResult.absolute_timestamp, FrameResult.id)
    ).all()
    if not frames:
        return 0

    frame_ids = [int(frame.id) for frame in frames]
    observations_by_frame: dict[int, list[TrackObservation]] = {}
    for observation in db.scalars(
        select(TrackObservation)
        .where(TrackObservation.frame_result_id.in_(frame_ids))
        .order_by(TrackObservation.frame_result_id, TrackObservation.track_id)
    ).all():
        observations_by_frame.setdefault(int(observation.frame_result_id), []).append(observation)

    points_by_key: dict[tuple[int, datetime], list[TrackPoint]] = {}
    for point in db.scalars(
        select(TrackPoint)
        .where(
            TrackPoint.analysis_result_version_id == source_result_version_id,
            TrackPoint.camera_id == camera_id,
            TrackPoint.absolute_timestamp >= window_start,
            TrackPoint.absolute_timestamp < window_end,
        )
        .order_by(TrackPoint.stream_session_id, TrackPoint.absolute_timestamp, TrackPoint.track_id)
    ).all():
        points_by_key.setdefault((int(point.stream_session_id), point.absolute_timestamp), []).append(point)

    auto_rule_ids = {
        int(rule.id)
        for rule in db.scalars(select(RegionRule).where(RegionRule.camera_id == camera_id)).all()
        if is_auto_behavior_rule(rule)
    }
    clean_events = db.scalars(
        select(TrackEvent)
        .where(
            TrackEvent.analysis_result_version_id == source_result_version_id,
            TrackEvent.camera_id == camera_id,
            TrackEvent.occurred_at >= window_start,
            TrackEvent.occurred_at < window_end,
            TrackEvent.event_type.in_(OPERATIONAL_EVENT_TYPES),
        )
        .order_by(TrackEvent.occurred_at, TrackEvent.id)
    ).all()

    stream_session_ids = sorted({int(frame.stream_session_id) for frame in frames})
    batches_by_session: dict[int, ResultIngestBatch] = {}
    next_frame_ids_by_old_id: dict[int, int] = {}
    for index, stream_session_id in enumerate(stream_session_ids, start=1):
        session_frames = [frame for frame in frames if int(frame.stream_session_id) == stream_session_id]
        source_batch = db.scalar(
            select(ResultIngestBatch)
            .where(
                ResultIngestBatch.analysis_result_version_id == source_result_version_id,
                ResultIngestBatch.camera_id == camera_id,
                ResultIngestBatch.stream_session_id == stream_session_id,
            )
            .order_by(ResultIngestBatch.batch_sequence.asc(), ResultIngestBatch.id.asc())
            .limit(1)
        )
        batch = ResultIngestBatch(
            analysis_result_version_id=target_result_version_id,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            dataset_slug=f"demo-fast-reanalysis-{camera_id}-{stream_session_id}",
            batch_sequence=index,
            payload_checksum=f"demo-fast-reanalysis-{target_result_version_id}-{camera_id}-{stream_session_id}",
            dataset_started_at=source_batch.dataset_started_at if source_batch is not None else session_frames[0].absolute_timestamp,
            frame_count=len(session_frames),
            status="accepted",
        )
        db.add(batch)
        db.flush()
        batches_by_session[stream_session_id] = batch

    for frame in frames:
        batch = batches_by_session[int(frame.stream_session_id)]
        copied = FrameResult(
            analysis_result_version_id=target_result_version_id,
            ingest_batch_id=batch.id,
            camera_id=frame.camera_id,
            stream_session_id=frame.stream_session_id,
            dataset_slug=batch.dataset_slug,
            source_frame_index=frame.source_frame_index,
            source_timestamp_ms=frame.source_timestamp_ms,
            absolute_timestamp=frame.absolute_timestamp,
            alignment_status=frame.alignment_status,
            raw_detections=frame.raw_detections,
            raw_events=frame.raw_events,
        )
        db.add(copied)
        db.flush()
        next_frame_ids_by_old_id[int(frame.id)] = int(copied.id)

        for observation in observations_by_frame.get(int(frame.id), []):
            db.add(
                TrackObservation(
                    frame_result_id=copied.id,
                    track_id=observation.track_id,
                    class_id=observation.class_id,
                    score=observation.score,
                    bbox_x1=observation.bbox_x1,
                    bbox_y1=observation.bbox_y1,
                    bbox_x2=observation.bbox_x2,
                    bbox_y2=observation.bbox_y2,
                )
            )
        for point in points_by_key.get((int(frame.stream_session_id), frame.absolute_timestamp), []):
            db.add(
                TrackPoint(
                    analysis_result_version_id=target_result_version_id,
                    camera_id=point.camera_id,
                    stream_session_id=point.stream_session_id,
                    track_id=point.track_id,
                    absolute_timestamp=point.absolute_timestamp,
                    anchor_x=point.anchor_x,
                    anchor_y=point.anchor_y,
                )
            )

    for event in clean_events:
        if int(event.rule_id) in auto_rule_ids and event.event_type in OPERATIONAL_EVENT_TYPES:
            continue
        db.add(
            TrackEvent(
                camera_id=event.camera_id,
                analysis_result_version_id=target_result_version_id,
                stream_session_id=event.stream_session_id,
                rule_id=event.rule_id,
                track_id=event.track_id,
                event_type=event.event_type,
                occurred_at=event.occurred_at,
                detail=event.detail,
            )
        )

    db.flush()
    return len(next_frame_ids_by_old_id)


def _try_fast_demo_reanalysis(
    *,
    job: AnalysisJob,
    requested_camera_ids: list[int],
    target_result_version_id: int,
    window_start: datetime,
    window_end: datetime,
) -> bool:
    if job.job_type != "offline_reanalysis" or not get_settings().analysis_demo_fast_reanalysis_enabled:
        return False

    with SessionLocal() as db:
        copied_frames = 0
        for camera_id in requested_camera_ids:
            source_version_id = _resolve_demo_reanalysis_source_version(
                db,
                job=job,
                camera_id=camera_id,
                window_start=window_start,
                window_end=window_end,
            )
            if source_version_id is None:
                db.rollback()
                return False
            copied_frames += _copy_demo_reanalysis_rows(
                db,
                camera_id=camera_id,
                source_result_version_id=source_version_id,
                target_result_version_id=target_result_version_id,
                window_start=window_start,
                window_end=window_end,
            )
        if copied_frames == 0:
            db.rollback()
            return False
        target_version = db.get(AnalysisResultVersion, target_result_version_id)
        if target_version is not None:
            target_version.is_active = True
        db.commit()
    return True


def _mark_job_terminal(
    *,
    lease: AnalysisJobLease,
    status: str,
    failure_reason: str | None = None,
    failure_stage: str | None = None,
    activate_target_version: bool = False,
) -> bool:
    with SessionLocal() as terminal_db:
        with lease.synchronized():
            if lease.lost:
                return False
            expected_token = lease.current_token
            finished_at = _next_lease_token(previous_token=expected_token)
            job = terminal_db.get(AnalysisJob, lease.job_id)
            if job is None:
                lease.lost = True
                return False
            job_values: dict[str, object] = {
                "status": status,
                "failure_reason": failure_reason,
                "failure_stage": failure_stage,
                "finished_at": finished_at,
                "updated_at": finished_at,
            }
            if status == "succeeded":
                job_values["progress_percent"] = 100

            updated_job = terminal_db.execute(
                update(AnalysisJob)
                .where(
                    AnalysisJob.id == lease.job_id,
                    AnalysisJob.status == "processing",
                    AnalysisJob.updated_at == expected_token,
                )
                .values(**job_values)
            )
            if not updated_job.rowcount:
                terminal_db.rollback()
                lease.lost = True
                return False

            updated_run = terminal_db.execute(
                update(AnalysisJobRun)
                .where(
                    AnalysisJobRun.id == lease.run_id,
                    AnalysisJobRun.status == "processing",
                )
                .values(
                    status=status,
                    failure_reason=failure_reason,
                    failure_stage=failure_stage,
                    heartbeat_at=finished_at,
                    finished_at=finished_at,
                )
            )
            if not updated_run.rowcount:
                terminal_db.rollback()
                lease.lost = True
                return False

            refresh_camera_id = _apply_auto_startup_terminal_session_state(
                terminal_db,
                job=job,
                status=status,
                failure_reason=failure_reason,
                failure_stage=failure_stage,
            )
            should_materialize_demo_cache = job.job_type == "auto_startup" and status == "succeeded"
            target_version = terminal_db.get(AnalysisResultVersion, job.target_result_version_id)
            if target_version is not None and status == "succeeded" and activate_target_version:
                target_version.is_active = True
            terminal_db.commit()
            lease.current_token = _normalize_utc(finished_at)
            if refresh_camera_id is not None:
                try:
                    publish_realtime_dashboard_refreshes(refresh_camera_id)
                except Exception:  # pragma: no cover - defensive logging path
                    LOGGER.exception(
                        "Failed to publish realtime dashboard refresh for auto-startup job %s",
                        lease.job_id,
                    )
            if should_materialize_demo_cache:
                try:
                    _materialize_auto_startup_demo_cache(job_id=lease.job_id)
                except Exception:  # pragma: no cover - defensive logging path
                    LOGGER.exception(
                        "Failed to materialize canonical demo cache for auto-startup job %s",
                        lease.job_id,
                    )
            return True


def run_analysis_queue_once(*, worker_id: str) -> int:
    with SessionLocal() as claim_db:
        recover_stale_analysis_jobs(claim_db)
        lease = _claim_next_analysis_job(claim_db, worker_id=worker_id)
        if lease is None:
            return 0

    with SessionLocal() as setup_db:
        job = setup_db.get(AnalysisJob, lease.job_id)
        if job is None:
            return 0
        target_version = setup_db.get(AnalysisResultVersion, job.target_result_version_id)
        if target_version is None:
            _mark_job_terminal(
                lease=lease,
                status="failed",
                failure_reason="Target result version does not exist",
                failure_stage="job_setup",
                activate_target_version=False,
            )
            return 1

        requested_camera_ids = list(job.requested_camera_ids)
        window_start = job.window_start
        window_end = job.window_end
        target_result_version_id = int(job.target_result_version_id)
        target_version_slug = target_version.slug

    with _analysis_job_heartbeat(lease=lease):
        try:
            if job.job_type == "offline_reanalysis" and _try_fast_demo_reanalysis(
                job=job,
                requested_camera_ids=requested_camera_ids,
                target_result_version_id=target_result_version_id,
                window_start=window_start,
                window_end=window_end,
            ):
                if not _update_job_progress(lease=lease, progress_percent=100):
                    return 1
                _mark_job_terminal(
                    lease=lease,
                    status="succeeded",
                    activate_target_version=True,
                )
                return 1

            total_cameras = max(len(requested_camera_ids), 1)
            for index, camera_id in enumerate(requested_camera_ids, start=1):
                if lease.is_lost():
                    return 1

                with SessionLocal() as camera_db:
                    camera = camera_db.get(Camera, camera_id)
                    if camera is None:
                        _mark_job_terminal(
                            lease=lease,
                            status="failed",
                            failure_reason=f"Camera {camera_id} does not exist",
                            failure_stage="job_setup",
                            activate_target_version=False,
                        )
                        return 1
                    camera_slug = camera.slug
                    if job.job_type == "auto_startup":
                        resolved_stream_session = _resolve_auto_startup_stream_session(camera_db, job=job)
                        if resolved_stream_session is None:
                            _mark_job_terminal(
                                lease=lease,
                                status="failed",
                                failure_reason=(
                                    f"Auto-startup stream session is unavailable for camera {camera_id}"
                                ),
                                failure_stage="job_setup",
                                activate_target_version=False,
                            )
                            return 1
                        resolved_stream_session_id = int(resolved_stream_session.id)
                        result_source_type = "realtime"
                    else:
                        resolved_stream_session_id = _resolve_history_stream_session_id(
                            db=camera_db,
                            camera_id=camera.id,
                            camera_slug=camera_slug,
                            window_start=window_start,
                            window_end=window_end,
                        )
                        result_source_type = "offline_reanalysis"
                    rebind_live_realtime_overlay = job.job_type != "auto_startup"

                with SessionLocal() as runner_db:
                    if job.job_type == "auto_startup":
                        batches = analysis_runner.run_live_startup_analysis_job(
                            db=runner_db,
                            camera_id=camera_id,
                            camera_slug=camera_slug,
                            stream_session_id=resolved_stream_session_id,
                            target_result_version_id=target_result_version_id,
                            analysis_job_run_id=lease.run_id,
                        )
                    else:
                        batches = analysis_runner.run_offline_reanalysis_job(
                            db=runner_db,
                            camera_id=camera_id,
                            camera_slug=camera_slug,
                            stream_session_id=resolved_stream_session_id,
                            window_start=window_start,
                            window_end=window_end,
                            target_result_version_id=target_result_version_id,
                            analysis_job_run_id=lease.run_id,
                            tracker_type=_parse_tracker_type(job),
                        )
                for batch in batches:
                    _ingest_reanalysis_batch(
                        result_source_type=result_source_type,
                        result_version_slug=target_version_slug,
                        rebind_live_realtime_overlay=rebind_live_realtime_overlay,
                        camera_id=camera_id,
                        camera_slug=camera_slug,
                        batch=batch,
                    )
                _clear_event_evaluator_cache(
                    camera_id=camera_id,
                    stream_session_id=resolved_stream_session_id,
                    version_id=target_result_version_id,
                )
                if not _update_job_progress(
                    lease=lease,
                    progress_percent=int(index / total_cameras * 100),
                ):
                    return 1

            _mark_job_terminal(
                lease=lease,
                status="succeeded",
                activate_target_version=True,
            )
        except analysis_runner.RunnerPreparationError as error:
            _mark_job_terminal(
                lease=lease,
                status="failed",
                failure_reason=str(error),
                failure_stage=error.failure_stage,
                activate_target_version=False,
            )
        except analysis_runner.TrackerExecutionError as error:
            _mark_job_terminal(
                lease=lease,
                status="failed",
                failure_reason=str(error),
                failure_stage=error.failure_stage,
                activate_target_version=False,
            )
        except analysis_runner.OfflineReanalysisRunnerError as error:
            _mark_job_terminal(
                lease=lease,
                status="failed",
                failure_reason=str(error),
                failure_stage=error.failure_stage,
                activate_target_version=False,
            )
        except AnalysisResultIngestError as error:
            _mark_job_terminal(
                lease=lease,
                status="failed",
                failure_reason=str(error),
                failure_stage="result_ingest",
                activate_target_version=False,
            )
        except ResultIngestConflictError as error:
            _mark_job_terminal(
                lease=lease,
                status="failed",
                failure_reason=str(error),
                failure_stage="result_ingest",
                activate_target_version=False,
            )
        except Exception as error:  # pragma: no cover - defensive path
            _mark_job_terminal(
                lease=lease,
                status="failed",
                failure_reason=str(error),
                failure_stage="job_setup",
                activate_target_version=False,
            )
            LOGGER.exception("Phase 8 analysis job %s failed", lease.job_id)
    return 1
