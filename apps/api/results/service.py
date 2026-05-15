from __future__ import annotations

import hashlib
import json
import logging
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Iterator, Mapping

from sqlalchemy import and_, asc, case, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.db.models import AnalysisJob, Camera, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.db.models.results import (
    AnalysisResultVersion,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
from apps.api.events.evaluator import TrackPointData
from apps.api.events import BEHAVIOR_EVENT_TYPES
from apps.api.events.service import (
    clear_evaluator_cache as _clear_evaluator_cache,
    generate_and_persist_events_for_frame as _generate_events,
    get_or_create_evaluator as _get_evaluator,
)
from apps.api.realtime import REALTIME_EVENT_SEVERITIES
from apps.api.realtime.event_hub import publish_overlay_updated, publish_result_events, publish_track_events
from apps.api.realtime.schemas import RealtimeEventRead
from apps.api.results.schemas import (
    AnalysisResultVersionRead,
    CameraResultStatusRead,
    ResultCoverageRead,
    ResultFrameIngest,
    ResultIngestBatchCreate,
    ResultIngestBatchRead,
    ResultOverlayFrameRead,
    ResultOverlayRead,
    ResultOverlayTrackRead,
    ResultTrackPointIngest,
)

LOGGER = logging.getLogger(__name__)


class ResultIngestConflictError(ValueError):
    """Raised when an ingest batch conflicts with existing persisted state."""


CANONICAL_REALTIME_RESULT_VERSION_SLUG = "realtime"
ALIGNMENT_GRACE_PERIOD = timedelta(milliseconds=250)

_VIDEO_RESOLUTION_CACHE: dict[int, tuple[int | None, int | None]] = {}


def _probe_video_resolution_for_camera(camera_id: int) -> tuple[int | None, int | None]:
    """Return (width, height) for a camera's source video.

    Lookup order:
    1. Process-local cache
    2. cameras.frame_width / frame_height persisted by
       apps/api/bootstrap/camera_resolutions.py at startup
    3. ffprobe fallback (only on cache + DB misses); the observed
       dimensions are written back to the DB so subsequent request-path
       calls skip the subprocess entirely.
    """
    if camera_id in _VIDEO_RESOLUTION_CACHE:
        return _VIDEO_RESOLUTION_CACHE[camera_id]

    width: int | None = None
    height: int | None = None

    camera_slug: str | None = None
    try:
        with SessionLocal() as session:
            row = session.execute(
                select(Camera.slug, Camera.frame_width, Camera.frame_height).where(
                    Camera.id == camera_id
                )
            ).one_or_none()
            if row is not None:
                camera_slug = str(row.slug) if row.slug is not None else None
                stored_width = row.frame_width
                stored_height = row.frame_height
                if stored_width is not None and stored_height is not None:
                    _VIDEO_RESOLUTION_CACHE[camera_id] = (int(stored_width), int(stored_height))
                    return int(stored_width), int(stored_height)
    except Exception:
        LOGGER.debug("Failed to read persisted frame size for camera %d", camera_id, exc_info=True)

    try:
        from apps.api.platform.subprocess import run_bounded
        from apps.api.settings import get_settings
        from apps.api.results.package import load_replay_dataset_manifest

        settings = get_settings()
        manifest = load_replay_dataset_manifest(settings.result_manifest_path)
        camera = None
        if camera_slug is not None:
            camera = manifest.channels_by_camera_slug.get(camera_slug)
        if camera is not None and camera.video_path.is_file():
            result = run_bounded(
                [
                    "ffprobe", "-v", "quiet",
                    "-show_entries", "stream=width,height",
                    "-of", "csv=p=0",
                    str(camera.video_path),
                ],
                kind="ffprobe",
                timeout=5.0,
            )
            if result.returncode == 0:
                parts = result.stdout.strip().split(",")
                if len(parts) >= 2:
                    width = int(parts[0])
                    height = int(parts[1])
    except Exception:
        LOGGER.debug("Failed to probe video resolution for camera %d", camera_id, exc_info=True)

    if width is not None and height is not None:
        try:
            with SessionLocal() as session:
                session.execute(
                    sa_update_camera_frame_dimensions(camera_id=camera_id, width=width, height=height)
                )
                session.commit()
        except Exception:
            LOGGER.debug("Failed to persist frame size for camera %d", camera_id, exc_info=True)

    _VIDEO_RESOLUTION_CACHE[camera_id] = (width, height)
    return width, height


def sa_update_camera_frame_dimensions(*, camera_id: int, width: int, height: int):
    """Return the UPDATE statement that persists a probed camera resolution."""

    from sqlalchemy import update

    return (
        update(Camera)
        .where(Camera.id == camera_id)
        .values(frame_width=width, frame_height=height)
    )


def _result_version_slug(source_type: str, result_version_slug: str | None = None) -> str:
    return result_version_slug or source_type


def _find_result_version(db: Session, result_version_slug: str) -> AnalysisResultVersion | None:
    return db.scalar(select(AnalysisResultVersion).where(AnalysisResultVersion.slug == result_version_slug))


def _insert_result_version_row(db: Session, version: AnalysisResultVersion) -> AnalysisResultVersion:
    with db.begin_nested():
        db.add(version)
        db.flush()
    return version


@contextmanager
def _write_transaction(db: Session) -> Iterator[None]:
    """Open a write scope that also works when the session already autobegan."""

    transaction = db.begin_nested() if db.in_transaction() else db.begin()
    with transaction:
        yield


def ensure_analysis_result_version(
    db: Session,
    source_type: str,
    result_version_slug: str | None = None,
) -> AnalysisResultVersion:
    """Return the requested analysis-result version row, creating it if needed."""

    version_slug = _result_version_slug(source_type, result_version_slug)
    existing = _find_result_version(db, version_slug)
    if existing is not None:
        if existing.source_type != source_type:
            raise ResultIngestConflictError(
                f"Result version slug '{version_slug}' is already registered for source type '{existing.source_type}'"
            )
        return existing

    version = AnalysisResultVersion(
        slug=version_slug,
        source_type=source_type,
        display_name=version_slug.replace("_", " ").replace("-", " ").title(),
        is_active=True,
    )
    try:
        return _insert_result_version_row(db, version)
    except IntegrityError:
        existing = _find_result_version(db, version_slug)
        if existing is None:
            raise
        if existing.source_type != source_type:
            raise ResultIngestConflictError(
                f"Result version slug '{version_slug}' is already registered for source type '{existing.source_type}'"
            )
        return existing


def _checksum(payload: ResultIngestBatchCreate) -> str:
    return hashlib.sha256(
        json.dumps(
            payload.model_dump(mode="json", exclude={"rebind_live_realtime_overlay"}),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _absolute_timestamp(payload: ResultIngestBatchCreate, frame: ResultFrameIngest) -> datetime:
    return payload.dataset_started_at + timedelta(milliseconds=payload.channel_offset_ms + frame.frame_timestamp_ms)


def _ensure_utc_timestamp(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_result_event_severity(event: dict[str, object]) -> str:
    severity = str(event.get("severity", "info"))
    if severity not in REALTIME_EVENT_SEVERITIES:
        return "info"
    return severity


def _build_realtime_events(frame_row: FrameResult) -> list[RealtimeEventRead]:
    occurred_at = _ensure_utc_timestamp(frame_row.absolute_timestamp)
    assert occurred_at is not None

    events: list[RealtimeEventRead] = []
    for index, event in enumerate(frame_row.raw_events or []):
        if str(event.get("event_type", "")) in BEHAVIOR_EVENT_TYPES:
            continue
        events.append(
            RealtimeEventRead(
                event_id=f"result-{frame_row.id}-{index}",
                camera_id=frame_row.camera_id,
                event_type=str(event.get("event_type", "result_event")),
                source_kind="result",
                severity=_normalize_result_event_severity(event),
                occurred_at=occurred_at,
                title=str(event.get("title") or event.get("event_type") or "Result event"),
                detail=None if event.get("detail") is None else str(event["detail"]),
                focus_recommended=bool(event.get("focus_recommended", False)),
                focus_reason=None if event.get("focus_reason") is None else str(event["focus_reason"]),
            )
        )
    return events


def _validate_frame_ordering(frames: list[ResultFrameIngest]) -> None:
    previous_timestamp_ms: int | None = None
    for frame in frames:
        if previous_timestamp_ms is not None and frame.frame_timestamp_ms < previous_timestamp_ms:
            raise ResultIngestConflictError(
                f"Result batch contains out of order timestamps: {frame.frame_timestamp_ms} < {previous_timestamp_ms}"
            )
        previous_timestamp_ms = frame.frame_timestamp_ms


def _frame_is_aligned(
    db: Session,
    *,
    camera_id: int,
    stream_session_id: int,
    absolute_timestamp: datetime,
) -> bool:
    writing_segment_floor = absolute_timestamp - ALIGNMENT_GRACE_PERIOD
    writing_segment_ceiling = absolute_timestamp + ALIGNMENT_GRACE_PERIOD
    return (
        db.scalar(
            select(RecordingSegment.id).where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.stream_session_id == stream_session_id,
                or_(
                    and_(
                        RecordingSegment.status == "writing",
                        RecordingSegment.start_timestamp <= writing_segment_ceiling,
                        RecordingSegment.end_timestamp >= writing_segment_floor,
                    ),
                    and_(
                        RecordingSegment.status != "writing",
                        RecordingSegment.start_timestamp <= absolute_timestamp,
                        RecordingSegment.end_timestamp >= absolute_timestamp,
                    ),
                ),
            )
        )
        is not None
    )


def _persist_track_points(
    db: Session,
    *,
    version_id: int,
    camera_id: int,
    stream_session_id: int,
    absolute_timestamp: datetime,
    points: list[ResultTrackPointIngest],
) -> None:
    for point in points:
        existing = _find_track_point(
            db,
            version_id=version_id,
            camera_id=camera_id,
            stream_session_id=stream_session_id,
            track_id=point.track_id,
            absolute_timestamp=absolute_timestamp,
        )
        if existing is not None:
            continue

        try:
            _insert_track_point_row(
                db,
                TrackPoint(
                    analysis_result_version_id=version_id,
                    camera_id=camera_id,
                    stream_session_id=stream_session_id,
                    track_id=point.track_id,
                    absolute_timestamp=absolute_timestamp,
                    anchor_x=point.anchor_x,
                    anchor_y=point.anchor_y,
                ),
            )
        except IntegrityError:
            if _find_track_point(
                db,
                version_id=version_id,
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                track_id=point.track_id,
                absolute_timestamp=absolute_timestamp,
            ) is None:
                raise


def _find_batch(
    db: Session,
    *,
    version_id: int,
    camera_id: int,
    stream_session_id: int,
    batch_sequence: int,
) -> ResultIngestBatch | None:
    return db.scalar(
        select(ResultIngestBatch).where(
            ResultIngestBatch.analysis_result_version_id == version_id,
            ResultIngestBatch.camera_id == camera_id,
            ResultIngestBatch.stream_session_id == stream_session_id,
            ResultIngestBatch.batch_sequence == batch_sequence,
        )
    )


def _find_frame_result(
    db: Session,
    *,
    version_id: int,
    camera_id: int,
    stream_session_id: int,
    absolute_timestamp: datetime,
    source_frame_index: int,
) -> FrameResult | None:
    return db.scalar(
        select(FrameResult).where(
            FrameResult.analysis_result_version_id == version_id,
            FrameResult.camera_id == camera_id,
            FrameResult.stream_session_id == stream_session_id,
            FrameResult.absolute_timestamp == absolute_timestamp,
            FrameResult.source_frame_index == source_frame_index,
        )
    )


def _latest_frame_result(
    db: Session,
    *,
    version_id: int,
    camera_id: int,
    stream_session_id: int,
) -> FrameResult | None:
    return db.scalar(
        select(FrameResult)
        .where(
            FrameResult.analysis_result_version_id == version_id,
            FrameResult.camera_id == camera_id,
            FrameResult.stream_session_id == stream_session_id,
        )
        .order_by(
            desc(FrameResult.absolute_timestamp),
            desc(FrameResult.source_frame_index),
            desc(FrameResult.id),
        )
    )


def _find_track_point(
    db: Session,
    *,
    version_id: int,
    camera_id: int,
    stream_session_id: int,
    track_id: int,
    absolute_timestamp: datetime,
) -> TrackPoint | None:
    return db.scalar(
        select(TrackPoint).where(
            TrackPoint.analysis_result_version_id == version_id,
            TrackPoint.camera_id == camera_id,
            TrackPoint.stream_session_id == stream_session_id,
            TrackPoint.track_id == track_id,
            TrackPoint.absolute_timestamp == absolute_timestamp,
        )
    )


def _insert_batch_row(db: Session, batch: ResultIngestBatch) -> ResultIngestBatch:
    db.add(batch)
    db.flush()
    return batch


def _insert_frame_row(db: Session, frame_row: FrameResult) -> FrameResult:
    db.add(frame_row)
    db.flush()
    return frame_row


def _insert_track_point_row(db: Session, point_row: TrackPoint) -> TrackPoint:
    db.add(point_row)
    db.flush()
    return point_row


def _build_ingest_batch_read(
    batch: ResultIngestBatch,
    *,
    result_version_slug: str,
    status: str | None = None,
) -> ResultIngestBatchRead:
    return ResultIngestBatchRead(
        camera_id=batch.camera_id,
        stream_session_id=batch.stream_session_id,
        result_version_id=batch.analysis_result_version_id,
        result_version_slug=result_version_slug,
        dataset_slug=batch.dataset_slug,
        batch_sequence=batch.batch_sequence,
        status=status or batch.status,
        duplicate_frame_count=batch.duplicate_frame_count,
        duplicate_delivery_count=batch.duplicate_delivery_count,
        alignment_warning_count=batch.alignment_warning_count,
        last_received_at=_ensure_utc_timestamp(batch.last_received_at),
    )


def _record_failed_batch_delivery(
    db: Session,
    *,
    payload: ResultIngestBatchCreate,
    version_id: int,
    checksum: str,
    error_detail: str,
) -> None:
    received_at = datetime.now(UTC)
    with _write_transaction(db):
        batch = _find_batch(
            db,
            version_id=version_id,
            camera_id=payload.camera_id,
            stream_session_id=payload.stream_session_id,
            batch_sequence=payload.batch_sequence,
        )
        if batch is None:
            batch = ResultIngestBatch(
                analysis_result_version_id=version_id,
                camera_id=payload.camera_id,
                stream_session_id=payload.stream_session_id,
                dataset_slug=payload.dataset_slug,
                batch_sequence=payload.batch_sequence,
                payload_checksum=checksum,
                dataset_started_at=payload.dataset_started_at,
                frame_count=len(payload.frames),
                duplicate_frame_count=0,
                duplicate_delivery_count=0,
                conflict_count=0,
                failed_delivery_count=0,
                alignment_warning_count=0,
                status="failed",
                last_error_detail=error_detail,
                last_received_at=received_at,
            )
            db.add(batch)
        else:
            batch.dataset_slug = payload.dataset_slug
            batch.dataset_started_at = payload.dataset_started_at
            batch.frame_count = len(payload.frames)
            batch.status = "failed"
            batch.last_error_detail = error_detail
            batch.last_received_at = received_at

        batch.failed_delivery_count += 1


def _record_conflict_batch_delivery(
    db: Session,
    *,
    payload: ResultIngestBatchCreate,
    version_id: int,
    checksum: str,
    error_detail: str,
) -> None:
    received_at = datetime.now(UTC)
    with _write_transaction(db):
        batch = _find_batch(
            db,
            version_id=version_id,
            camera_id=payload.camera_id,
            stream_session_id=payload.stream_session_id,
            batch_sequence=payload.batch_sequence,
        )
        if batch is None:
            batch = ResultIngestBatch(
                analysis_result_version_id=version_id,
                camera_id=payload.camera_id,
                stream_session_id=payload.stream_session_id,
                dataset_slug=payload.dataset_slug,
                batch_sequence=payload.batch_sequence,
                payload_checksum=checksum,
                dataset_started_at=payload.dataset_started_at,
                frame_count=len(payload.frames),
                duplicate_frame_count=0,
                duplicate_delivery_count=0,
                conflict_count=0,
                failed_delivery_count=0,
                alignment_warning_count=0,
                status="conflict",
                last_error_detail=error_detail,
                last_received_at=received_at,
            )
            db.add(batch)
        else:
            batch.last_error_detail = error_detail
            if batch.status != "accepted":
                batch.last_received_at = received_at
                batch.status = "conflict"

        batch.conflict_count += 1


def _resolve_effective_version_id_for_camera(
    db: Session,
    camera_id: int,
    *,
    result_version_id: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> int | None:
    del camera_id, start, end
    if result_version_id is not None:
        return result_version_id

    return db.scalar(
        select(AnalysisResultVersion.id).where(
            AnalysisResultVersion.slug == CANONICAL_REALTIME_RESULT_VERSION_SLUG
        )
    )


def _resolve_camera_effective_result_version_ids(
    db: Session,
    camera_ids: list[int],
    *,
    result_version_id: int | None = None,
    result_version_ids_by_camera: Mapping[int, int | None] | None = None,
) -> tuple[dict[int, int | None], set[int]]:
    effective_version_ids_by_camera: dict[int, int | None] = {}
    authoritative_none_camera_ids: set[int] = set()

    cached_default_version_id = result_version_id
    default_version_loaded = result_version_id is not None
    for camera_id in camera_ids:
        has_authoritative_version_override = (
            result_version_ids_by_camera is not None and camera_id in result_version_ids_by_camera
        )
        if has_authoritative_version_override:
            effective_version_id = result_version_ids_by_camera[camera_id]
            if effective_version_id is None:
                authoritative_none_camera_ids.add(camera_id)
        else:
            if not default_version_loaded:
                cached_default_version_id = _resolve_effective_version_id_for_camera(
                    db,
                    camera_id,
                    result_version_id=result_version_id,
                )
                default_version_loaded = True
            effective_version_id = cached_default_version_id
        effective_version_ids_by_camera[camera_id] = effective_version_id

    return effective_version_ids_by_camera, authoritative_none_camera_ids


def _build_camera_result_filters(
    camera_ids: list[int],
    *,
    effective_version_ids_by_camera: Mapping[int, int | None],
    authoritative_none_camera_ids: set[int],
    camera_column,
    version_column,
) -> list[object]:
    filters = []
    for camera_id in camera_ids:
        if camera_id in authoritative_none_camera_ids:
            continue
        effective_version_id = effective_version_ids_by_camera[camera_id]
        if effective_version_id is None:
            filters.append(camera_column == camera_id)
            continue
        filters.append(
            and_(
                camera_column == camera_id,
                version_column == effective_version_id,
            )
        )
    return filters
def list_analysis_result_versions(
    db: Session,
    *,
    camera_id: int,
    window_start: datetime,
    window_end: datetime,
    include_selected_version_id: int | None = None,
) -> list[AnalysisResultVersionRead]:
    def _job_overlaps_requested_window(job: AnalysisJob) -> bool:
        return _ensure_utc_timestamp(job.window_start) < window_end and _ensure_utc_timestamp(job.window_end) > window_start

    rows = db.execute(
        select(
            AnalysisResultVersion,
            func.count(FrameResult.id).label("frame_count"),
        )
        .outerjoin(
            FrameResult,
            (FrameResult.analysis_result_version_id == AnalysisResultVersion.id)
            & (FrameResult.camera_id == camera_id)
            & (FrameResult.absolute_timestamp >= window_start)
            & (FrameResult.absolute_timestamp <= window_end),
        )
        .where(
            (AnalysisResultVersion.is_active.is_(True))
            | (AnalysisResultVersion.id == include_selected_version_id)
        )
        .group_by(AnalysisResultVersion.id)
        .order_by(
            desc(case((AnalysisResultVersion.source_type == "offline_reanalysis", 1), else_=0)),
            desc(AnalysisResultVersion.created_at),
            desc(AnalysisResultVersion.id),
        )
    ).all()
    version_ids = [version.id for version, _frame_count in rows]
    relevant_job_flags: dict[int, dict[str, bool]] = {
        version_id: {"has_queued": False, "has_processing": False, "has_failed": False}
        for version_id in version_ids
    }
    if version_ids:
        jobs = db.scalars(
            select(AnalysisJob).where(AnalysisJob.target_result_version_id.in_(version_ids))
        ).all()
        for job in jobs:
            if camera_id not in list(job.requested_camera_ids or []):
                continue
            if not _job_overlaps_requested_window(job):
                continue
            flags = relevant_job_flags.setdefault(
                job.target_result_version_id,
                {"has_queued": False, "has_processing": False, "has_failed": False},
            )
            if job.status == "queued":
                flags["has_queued"] = True
            elif job.status == "processing":
                flags["has_processing"] = True
            elif job.status == "failed":
                flags["has_failed"] = True

    def _availability_state(
        *,
        is_active: bool,
        frame_count: int,
        has_queued: bool,
        has_processing: bool,
        has_failed: bool,
    ) -> str:
        if has_queued or has_processing:
            return "incomplete"
        if has_failed:
            return "degraded"
        if frame_count == 0:
            return "no_coverage" if is_active else "incomplete"
        if is_active:
            return "covered"
        return "incomplete"

    return [
        AnalysisResultVersionRead(
            id=version.id,
            slug=version.slug,
            source_type=version.source_type,
            display_name=version.display_name,
            is_active=version.is_active,
            availability_state=_availability_state(
                is_active=version.is_active,
                frame_count=int(frame_count or 0),
                has_queued=relevant_job_flags.get(version.id, {}).get("has_queued", False),
                has_processing=relevant_job_flags.get(version.id, {}).get("has_processing", False),
                has_failed=relevant_job_flags.get(version.id, {}).get("has_failed", False),
            ),
            created_at=_ensure_utc_timestamp(version.created_at),
        )
        for version, frame_count in rows
    ]


def ingest_result_batch(db: Session, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
    """Persist a versioned analysis result batch with batch and record idempotency."""

    checksum = _checksum(payload)
    conflict_message: str | None = None
    duplicate_response: ResultIngestBatchRead | None = None
    accepted_response: ResultIngestBatchRead | None = None
    created_events: list[RealtimeEventRead] = []
    version_id: int | None = None
    diagnostics_allowed = False
    try:
        with _write_transaction(db):
            version = ensure_analysis_result_version(db, payload.result_source_type, payload.result_version_slug)
            version_id = version.id
            camera = db.get(Camera, payload.camera_id)
            if camera is None:
                raise ResultIngestConflictError(f"Camera {payload.camera_id} does not exist")
            if camera.slug != payload.camera_slug:
                raise ResultIngestConflictError(
                    f"Camera slug '{payload.camera_slug}' does not match camera {payload.camera_id}"
                )
            stream_session = db.get(StreamSession, payload.stream_session_id)
            if stream_session is None or stream_session.camera_id != payload.camera_id:
                raise ResultIngestConflictError(
                    f"Stream session {payload.stream_session_id} does not belong to camera {payload.camera_id}"
                )
            requires_active_stream_session = payload.result_source_type not in (
                "offline_reanalysis",
                "realtime",  # demo replay datasets cycle through EOF/reconnect
            )
            if requires_active_stream_session and (
                stream_session.status == "stopped" or stream_session.stopped_at is not None
            ):
                raise ResultIngestConflictError(
                    f"Stream session {payload.stream_session_id} is not active for result ingest"
                )
            diagnostics_allowed = True
            existing_batch = _find_batch(
                db,
                version_id=version.id,
                camera_id=payload.camera_id,
                stream_session_id=payload.stream_session_id,
                batch_sequence=payload.batch_sequence,
            )
            if existing_batch is not None:
                if existing_batch.payload_checksum != checksum:
                    conflict_message = f"Batch sequence {payload.batch_sequence} conflicts with an existing checksum"
                    existing_batch.conflict_count += 1
                    existing_batch.last_error_detail = conflict_message
                    if existing_batch.status != "accepted":
                        existing_batch.last_received_at = datetime.now(UTC)
                elif existing_batch.status == "accepted":
                    existing_batch.duplicate_delivery_count += 1
                    existing_batch.last_error_detail = None
                    existing_batch.last_received_at = datetime.now(UTC)
                    duplicate_response = _build_ingest_batch_read(
                        existing_batch,
                        result_version_slug=version.slug,
                        status="duplicate_ignored",
                    )

            if conflict_message is not None or duplicate_response is not None:
                pass
            else:
                _validate_frame_ordering(payload.frames)
                received_at = datetime.now(UTC)
                latest_frame = _latest_frame_result(
                    db,
                    version_id=version.id,
                    camera_id=payload.camera_id,
                    stream_session_id=payload.stream_session_id,
                )

                if existing_batch is not None:
                    batch = existing_batch
                    batch.dataset_slug = payload.dataset_slug
                    batch.payload_checksum = checksum
                    batch.dataset_started_at = payload.dataset_started_at
                    batch.frame_count = len(payload.frames)
                    batch.duplicate_frame_count = 0
                    batch.alignment_warning_count = 0
                    batch.status = "accepted"
                    batch.last_error_detail = None
                    batch.last_received_at = received_at
                else:
                    batch = ResultIngestBatch(
                        analysis_result_version_id=version.id,
                        camera_id=payload.camera_id,
                        stream_session_id=payload.stream_session_id,
                        dataset_slug=payload.dataset_slug,
                        batch_sequence=payload.batch_sequence,
                        payload_checksum=checksum,
                        dataset_started_at=payload.dataset_started_at,
                        frame_count=len(payload.frames),
                        duplicate_frame_count=0,
                        duplicate_delivery_count=0,
                        conflict_count=0,
                        failed_delivery_count=0,
                        alignment_warning_count=0,
                        status="accepted",
                        last_error_detail=None,
                        last_received_at=received_at,
                    )
                    try:
                        _insert_batch_row(db, batch)
                    except IntegrityError:
                        existing_batch = _find_batch(
                            db,
                            version_id=version.id,
                            camera_id=payload.camera_id,
                            stream_session_id=payload.stream_session_id,
                            batch_sequence=payload.batch_sequence,
                        )
                        if existing_batch is None:
                            raise
                        if existing_batch.payload_checksum != checksum:
                            raise ResultIngestConflictError(
                                f"Batch sequence {payload.batch_sequence} conflicts with an existing checksum"
                            )
                        existing_batch.duplicate_delivery_count += 1
                        existing_batch.last_error_detail = None
                        existing_batch.last_received_at = received_at
                        duplicate_response = _build_ingest_batch_read(
                            existing_batch,
                            result_version_slug=version.slug,
                            status="duplicate_ignored",
                        )

                if duplicate_response is None:
                    for frame in payload.frames:
                        absolute_timestamp = _absolute_timestamp(payload, frame)
                        existing_frame = _find_frame_result(
                            db,
                            version_id=version.id,
                            camera_id=payload.camera_id,
                            stream_session_id=payload.stream_session_id,
                            absolute_timestamp=absolute_timestamp,
                            source_frame_index=frame.frame_index,
                        )
                        if existing_frame is not None:
                            batch.duplicate_frame_count += 1
                            continue

                        if latest_frame is not None and (
                            absolute_timestamp,
                            frame.frame_index,
                        ) < (
                            _ensure_utc_timestamp(latest_frame.absolute_timestamp),
                            latest_frame.source_frame_index,
                        ):
                            raise ResultIngestConflictError(
                                "Result batch contains timestamps earlier than the persisted result timeline"
                            )

                        aligned = _frame_is_aligned(
                            db,
                            camera_id=payload.camera_id,
                            stream_session_id=payload.stream_session_id,
                            absolute_timestamp=absolute_timestamp,
                        )
                        if not aligned:
                            batch.alignment_warning_count += 1

                        frame_row = FrameResult(
                            analysis_result_version_id=version.id,
                            ingest_batch_id=batch.id,
                            camera_id=payload.camera_id,
                            stream_session_id=payload.stream_session_id,
                            dataset_slug=payload.dataset_slug,
                            source_frame_index=frame.frame_index,
                            source_timestamp_ms=frame.frame_timestamp_ms,
                            absolute_timestamp=absolute_timestamp,
                            alignment_status="aligned" if aligned else "unaligned",
                            raw_detections=frame.detections,
                            raw_events=frame.events,
                        )
                        try:
                            _insert_frame_row(db, frame_row)
                        except IntegrityError:
                            existing_frame = _find_frame_result(
                                db,
                                version_id=version.id,
                                camera_id=payload.camera_id,
                                stream_session_id=payload.stream_session_id,
                                absolute_timestamp=absolute_timestamp,
                                source_frame_index=frame.frame_index,
                            )
                            if existing_frame is None:
                                raise
                            batch.duplicate_frame_count += 1
                            continue
                        created_events.extend(_build_realtime_events(frame_row))

                        for track in frame.tracks:
                            db.add(
                                TrackObservation(
                                    frame_result_id=frame_row.id,
                                    track_id=track.track_id,
                                    class_id=track.class_id,
                                    score=track.score,
                                    bbox_x1=track.bbox[0],
                                    bbox_y1=track.bbox[1],
                                    bbox_x2=track.bbox[2],
                                    bbox_y2=track.bbox[3],
                                )
                            )

                        _persist_track_points(
                            db,
                            version_id=version.id,
                            camera_id=payload.camera_id,
                            stream_session_id=payload.stream_session_id,
                            absolute_timestamp=absolute_timestamp,
                            points=frame.track_points,
                        )

                        try:
                            evaluator = _get_evaluator(
                                payload.camera_id,
                                payload.stream_session_id,
                                version.id,
                                db,
                            )
                            tp_data = [
                                TrackPointData.from_pixel(track_id=pt.track_id, pixel_x=pt.anchor_x, pixel_y=pt.anchor_y)
                                for pt in frame.track_points
                            ]
                            _generate_events(
                                db,
                                evaluator=evaluator,
                                camera_id=payload.camera_id,
                                analysis_result_version_id=version.id,
                                stream_session_id=payload.stream_session_id,
                                track_points=tp_data,
                                frame_timestamp=absolute_timestamp,
                            )
                        except Exception:
                            LOGGER.debug(
                                "Event generation failed for camera %s frame %s",
                                payload.camera_id,
                                frame.frame_index,
                                exc_info=True,
                            )

                        latest_frame = frame_row

                    if duplicate_response is None:
                        accepted_response = _build_ingest_batch_read(batch, result_version_slug=version.slug)
        if conflict_message is not None:
            raise ResultIngestConflictError(conflict_message)
        if duplicate_response is not None:
            return duplicate_response
        if accepted_response is None:
            raise RuntimeError("Result ingest finished without an acknowledgment")
    except ResultIngestConflictError as error:
        db.rollback()
        db.expunge_all()
        if diagnostics_allowed and version_id is not None and conflict_message is None:
            _record_conflict_batch_delivery(
                db,
                payload=payload,
                version_id=version_id,
                checksum=checksum,
                error_detail=str(error),
            )
        raise
    except Exception as error:
        db.rollback()
        db.expunge_all()
        if diagnostics_allowed and version_id is not None:
            _record_failed_batch_delivery(
                db,
                payload=payload,
                version_id=version_id,
                checksum=checksum,
                error_detail=str(error),
            )
        raise
    if accepted_response is not None:
        try:
            publish_result_events(created_events)
        except Exception:
            LOGGER.exception(
                "Failed to publish realtime result events for camera %s batch %s",
                accepted_response.camera_id,
                accepted_response.batch_sequence,
            )
        try:
            publish_overlay_updated(
                camera_id=accepted_response.camera_id,
                result_version_id=accepted_response.result_version_id,
                result_version_slug=accepted_response.result_version_slug,
            )
        except Exception:
            LOGGER.exception(
                "Failed to publish realtime overlay update for camera %s batch %s",
                accepted_response.camera_id,
                accepted_response.batch_sequence,
            )
        return accepted_response


def list_camera_result_statuses(
    db: Session,
    camera_ids: list[int],
    runtime_snapshots: Mapping[int, object],
    *,
    result_version_id: int | None = None,
    result_version_ids_by_camera: Mapping[int, int | None] | None = None,
) -> list[CameraResultStatusRead]:
    """Aggregate latest result-ingest status for each camera."""

    if not camera_ids:
        return []

    effective_version_ids_by_camera, authoritative_none_camera_ids = _resolve_camera_effective_result_version_ids(
        db,
        camera_ids,
        result_version_id=result_version_id,
        result_version_ids_by_camera=result_version_ids_by_camera,
    )
    batch_filters = _build_camera_result_filters(
        camera_ids,
        effective_version_ids_by_camera=effective_version_ids_by_camera,
        authoritative_none_camera_ids=authoritative_none_camera_ids,
        camera_column=ResultIngestBatch.camera_id,
        version_column=ResultIngestBatch.analysis_result_version_id,
    )
    frame_filters = _build_camera_result_filters(
        camera_ids,
        effective_version_ids_by_camera=effective_version_ids_by_camera,
        authoritative_none_camera_ids=authoritative_none_camera_ids,
        camera_column=FrameResult.camera_id,
        version_column=FrameResult.analysis_result_version_id,
    )

    latest_batches_by_camera: dict[int, object] = {}
    latest_successful_batches_by_camera: dict[int, object] = {}
    batch_totals_by_camera: dict[int, object] = {}
    latest_frames_by_camera: dict[int, object] = {}
    versions_by_id: dict[int, AnalysisResultVersion] = {}

    if batch_filters:
        ranked_latest_batches = (
            select(
                ResultIngestBatch.camera_id.label("camera_id"),
                ResultIngestBatch.analysis_result_version_id.label("result_version_id"),
                ResultIngestBatch.stream_session_id.label("stream_session_id"),
                ResultIngestBatch.batch_sequence.label("batch_sequence"),
                ResultIngestBatch.dataset_slug.label("dataset_slug"),
                ResultIngestBatch.last_received_at.label("last_received_at"),
                func.row_number()
                .over(
                    partition_by=ResultIngestBatch.camera_id,
                    order_by=(desc(ResultIngestBatch.last_received_at), desc(ResultIngestBatch.id)),
                )
                .label("batch_rank"),
            )
            .where(or_(*batch_filters))
            .subquery()
        )
        latest_batches_by_camera = {
            int(row.camera_id): row
            for row in db.execute(
                select(
                    ranked_latest_batches.c.camera_id,
                    ranked_latest_batches.c.result_version_id,
                    ranked_latest_batches.c.stream_session_id,
                    ranked_latest_batches.c.batch_sequence,
                    ranked_latest_batches.c.dataset_slug,
                    ranked_latest_batches.c.last_received_at,
                ).where(ranked_latest_batches.c.batch_rank == 1)
            ).all()
        }

        ranked_latest_successful_batches = (
            select(
                ResultIngestBatch.camera_id.label("camera_id"),
                ResultIngestBatch.last_received_at.label("last_received_at"),
                ResultIngestBatch.alignment_warning_count.label("alignment_warning_count"),
                func.row_number()
                .over(
                    partition_by=ResultIngestBatch.camera_id,
                    order_by=(desc(ResultIngestBatch.last_received_at), desc(ResultIngestBatch.id)),
                )
                .label("successful_rank"),
            )
            .where(or_(*batch_filters), ResultIngestBatch.status == "accepted")
            .subquery()
        )
        latest_successful_batches_by_camera = {
            int(row.camera_id): row
            for row in db.execute(
                select(
                    ranked_latest_successful_batches.c.camera_id,
                    ranked_latest_successful_batches.c.last_received_at,
                    ranked_latest_successful_batches.c.alignment_warning_count,
                ).where(ranked_latest_successful_batches.c.successful_rank == 1)
            ).all()
        }

        batch_totals_by_camera = {
            int(row.camera_id): row
            for row in db.execute(
                select(
                    ResultIngestBatch.camera_id.label("camera_id"),
                    func.coalesce(func.sum(ResultIngestBatch.duplicate_delivery_count), 0).label(
                        "duplicate_delivery_count_total"
                    ),
                    func.coalesce(func.sum(ResultIngestBatch.alignment_warning_count), 0).label(
                        "alignment_warning_count_total"
                    ),
                )
                .where(or_(*batch_filters))
                .group_by(ResultIngestBatch.camera_id)
            ).all()
        }

    if frame_filters:
        ranked_latest_frames = (
            select(
                FrameResult.camera_id.label("camera_id"),
                FrameResult.absolute_timestamp.label("absolute_timestamp"),
                func.row_number()
                .over(
                    partition_by=FrameResult.camera_id,
                    order_by=(desc(FrameResult.absolute_timestamp), desc(FrameResult.id)),
                )
                .label("frame_rank"),
            )
            .where(or_(*frame_filters))
            .subquery()
        )
        latest_frames_by_camera = {
            int(row.camera_id): row
            for row in db.execute(
                select(
                    ranked_latest_frames.c.camera_id,
                    ranked_latest_frames.c.absolute_timestamp,
                ).where(ranked_latest_frames.c.frame_rank == 1)
            ).all()
        }

    resolved_version_ids = set()
    for camera_id in camera_ids:
        if camera_id in authoritative_none_camera_ids:
            continue
        resolved_version_id = (
            latest_batches_by_camera[camera_id].result_version_id
            if camera_id in latest_batches_by_camera
            else effective_version_ids_by_camera[camera_id]
        )
        if resolved_version_id is not None:
            resolved_version_ids.add(int(resolved_version_id))
    if resolved_version_ids:
        versions_by_id = {
            version.id: version
            for version in db.scalars(
                select(AnalysisResultVersion).where(AnalysisResultVersion.id.in_(resolved_version_ids))
            ).all()
        }

    statuses: list[CameraResultStatusRead] = []
    for camera_id in camera_ids:
        effective_version_id = effective_version_ids_by_camera[camera_id]
        runtime_snapshot = runtime_snapshots.get(camera_id)
        runtime_dataset_slug = getattr(runtime_snapshot, "dataset_slug", None)
        latest_alignment_warning_count = getattr(runtime_snapshot, "alignment_warning_count", None)
        if camera_id in authoritative_none_camera_ids:
            statuses.append(
                CameraResultStatusRead(
                    camera_id=camera_id,
                    result_version_id=None,
                    result_version_slug=None,
                    dataset_slug=runtime_dataset_slug,
                    replay_state=getattr(runtime_snapshot, "replay_state", "idle"),
                    publisher_active=getattr(runtime_snapshot, "publisher_active", False),
                    latest_stream_session_id=None,
                    latest_batch_sequence=None,
                    last_successful_ingest_at=None,
                    latest_frame_timestamp=None,
                    duplicate_delivery_count_total=0,
                    latest_alignment_warning_count=int(latest_alignment_warning_count or 0),
                    alignment_warning_count_total=0,
                    latest_error=getattr(runtime_snapshot, "last_publish_error", None),
                )
            )
            continue
        latest_batch = latest_batches_by_camera.get(camera_id)
        latest_successful_batch = latest_successful_batches_by_camera.get(camera_id)
        latest_frame = latest_frames_by_camera.get(camera_id)
        batch_totals = batch_totals_by_camera.get(camera_id)
        resolved_version_id = latest_batch.result_version_id if latest_batch is not None else effective_version_id
        version = versions_by_id.get(int(resolved_version_id)) if resolved_version_id is not None else None
        duplicate_delivery_count_total = (
            batch_totals.duplicate_delivery_count_total if batch_totals is not None else 0
        )
        alignment_warning_count_total = (
            batch_totals.alignment_warning_count_total if batch_totals is not None else 0
        )
        if latest_alignment_warning_count is None:
            latest_alignment_warning_count = (
                latest_successful_batch.alignment_warning_count if latest_successful_batch is not None else 0
            )

        statuses.append(
            CameraResultStatusRead(
                camera_id=camera_id,
                result_version_id=resolved_version_id,
                result_version_slug=version.slug if version is not None else None,
                dataset_slug=runtime_dataset_slug or (latest_batch.dataset_slug if latest_batch is not None else None),
                replay_state=getattr(runtime_snapshot, "replay_state", "idle"),
                publisher_active=getattr(runtime_snapshot, "publisher_active", False),
                latest_stream_session_id=latest_batch.stream_session_id if latest_batch is not None else None,
                latest_batch_sequence=latest_batch.batch_sequence if latest_batch is not None else None,
                last_successful_ingest_at=(
                    _ensure_utc_timestamp(latest_successful_batch.last_received_at)
                    if latest_successful_batch is not None
                    else None
                ),
                latest_frame_timestamp=(
                    _ensure_utc_timestamp(latest_frame.absolute_timestamp) if latest_frame is not None else None
                ),
                duplicate_delivery_count_total=int(duplicate_delivery_count_total or 0),
                latest_alignment_warning_count=int(latest_alignment_warning_count or 0),
                alignment_warning_count_total=int(alignment_warning_count_total or 0),
                latest_error=getattr(runtime_snapshot, "last_publish_error", None),
            )
        )

    return statuses


def list_camera_latest_frame_summaries(
    db: Session,
    camera_ids: list[int],
    *,
    result_version_id: int | None = None,
    result_version_ids_by_camera: Mapping[int, int | None] | None = None,
) -> dict[int, dict[str, int]]:
    """Return latest-frame detection/track counts per camera."""

    if not camera_ids:
        return {}

    effective_version_ids_by_camera, authoritative_none_camera_ids = _resolve_camera_effective_result_version_ids(
        db,
        camera_ids,
        result_version_id=result_version_id,
        result_version_ids_by_camera=result_version_ids_by_camera,
    )
    summaries: dict[int, dict[str, int]] = {
        camera_id: {
            "latest_detection_count": 0,
            "latest_track_count": 0,
        }
        for camera_id in camera_ids
    }
    frame_filters = _build_camera_result_filters(
        camera_ids,
        effective_version_ids_by_camera=effective_version_ids_by_camera,
        authoritative_none_camera_ids=authoritative_none_camera_ids,
        camera_column=FrameResult.camera_id,
        version_column=FrameResult.analysis_result_version_id,
    )

    if not frame_filters:
        return summaries

    ranked_latest_frames = (
        select(
            FrameResult.id.label("frame_result_id"),
            FrameResult.camera_id.label("camera_id"),
            FrameResult.raw_detections.label("raw_detections"),
            func.row_number()
            .over(
                partition_by=FrameResult.camera_id,
                order_by=(desc(FrameResult.absolute_timestamp), desc(FrameResult.id)),
            )
            .label("frame_rank"),
        )
        .where(or_(*frame_filters))
        .subquery()
    )
    latest_frame_rows = db.execute(
        select(
            ranked_latest_frames.c.camera_id,
            ranked_latest_frames.c.frame_result_id,
            ranked_latest_frames.c.raw_detections,
        ).where(ranked_latest_frames.c.frame_rank == 1)
    ).all()

    latest_frame_ids = [int(row.frame_result_id) for row in latest_frame_rows]
    latest_track_counts_by_frame_id: dict[int, int] = {}
    if latest_frame_ids:
        latest_track_counts_by_frame_id = {
            int(frame_result_id): int(track_count)
            for frame_result_id, track_count in db.execute(
                select(
                    TrackObservation.frame_result_id,
                    func.count(TrackObservation.id),
                )
                .where(TrackObservation.frame_result_id.in_(latest_frame_ids))
                .group_by(TrackObservation.frame_result_id)
            ).all()
        }

    for row in latest_frame_rows:
        summaries[int(row.camera_id)] = {
            "latest_detection_count": len(row.raw_detections or []),
            "latest_track_count": latest_track_counts_by_frame_id.get(int(row.frame_result_id), 0),
        }

    return summaries

def query_camera_result_overlay(
    db: Session,
    camera_id: int,
    *,
    start: datetime,
    end: datetime,
    result_version_id: int | None = None,
    stream_session_id: int | None = None,
) -> ResultOverlayRead:
    """Return frame and track overlays for a camera/time window."""

    effective_version_id = _resolve_effective_version_id_for_camera(
        db,
        camera_id,
        result_version_id=result_version_id,
        start=start,
        end=end,
    )
    frame_filters = [
        FrameResult.camera_id == camera_id,
        FrameResult.absolute_timestamp >= start,
        FrameResult.absolute_timestamp <= end,
    ]
    if effective_version_id is not None:
        frame_filters.append(FrameResult.analysis_result_version_id == effective_version_id)
    if stream_session_id is not None:
        frame_filters.append(FrameResult.stream_session_id == stream_session_id)

    frame_rows = db.scalars(
        select(FrameResult).where(*frame_filters).order_by(asc(FrameResult.absolute_timestamp), asc(FrameResult.id))
    ).all()

    # Fallback for demo replay: if the requested time window returns no data
    # (because demo datasets use historical timestamps), fetch frames covering
    # the entire source video, sampled at ~5fps to keep response size manageable.
    if not frame_rows and effective_version_id is not None:
        _SAMPLE_INTERVAL_MS = 200  # 5 fps sampling
        fallback_filters = [
            FrameResult.camera_id == camera_id,
            FrameResult.analysis_result_version_id == effective_version_id,
            FrameResult.source_timestamp_ms.is_not(None),
        ]
        fallback_frame_filters = [
            FrameResult.camera_id == camera_id,
            FrameResult.analysis_result_version_id == effective_version_id,
        ]
        if stream_session_id is not None:
            fallback_filters.append(FrameResult.stream_session_id == stream_session_id)
            fallback_frame_filters.append(FrameResult.stream_session_id == stream_session_id)
        all_source_ms = db.execute(
            select(FrameResult.source_timestamp_ms)
            .where(*fallback_filters)
            .distinct()
            .order_by(asc(FrameResult.source_timestamp_ms))
        ).scalars().all()
        if all_source_ms:
            # Sample: pick one timestamp every _SAMPLE_INTERVAL_MS
            sampled_ms: list[int] = []
            next_threshold = 0
            for ms in all_source_ms:
                if ms >= next_threshold:
                    sampled_ms.append(ms)
                    next_threshold = ms + _SAMPLE_INTERVAL_MS
            frame_rows = db.scalars(
                select(FrameResult)
                .where(
                    *fallback_frame_filters,
                    FrameResult.source_timestamp_ms.in_(sampled_ms),
                )
                .order_by(asc(FrameResult.source_timestamp_ms), asc(FrameResult.id))
            ).all()
            # Deduplicate: keep only one frame per source_timestamp_ms
            seen_ms: set[int | None] = set()
            deduped: list[FrameResult] = []
            for fr in frame_rows:
                if fr.source_timestamp_ms not in seen_ms:
                    seen_ms.add(fr.source_timestamp_ms)
                    deduped.append(fr)
            frame_rows = deduped

    track_rows_by_frame_id: dict[int, list[TrackObservation]] = {}
    if frame_rows:
        frame_ids = [frame_row.id for frame_row in frame_rows]
        track_rows = db.scalars(
            select(TrackObservation)
            .where(TrackObservation.frame_result_id.in_(frame_ids))
            .order_by(
                asc(TrackObservation.frame_result_id),
                asc(TrackObservation.track_id),
                asc(TrackObservation.id),
            )
        ).all()
        for track_row in track_rows:
            track_rows_by_frame_id.setdefault(int(track_row.frame_result_id), []).append(track_row)

    frames: list[ResultOverlayFrameRead] = []
    for frame_row in frame_rows:
        track_rows = track_rows_by_frame_id.get(int(frame_row.id), [])
        frames.append(
            ResultOverlayFrameRead(
                id=frame_row.id,
                absolute_timestamp=_ensure_utc_timestamp(frame_row.absolute_timestamp),
                source_timestamp_ms=frame_row.source_timestamp_ms,
                alignment_status=frame_row.alignment_status,
                detections=frame_row.raw_detections,
                tracks=[
                    ResultOverlayTrackRead(
                        track_id=track_row.track_id,
                        bbox=[track_row.bbox_x1, track_row.bbox_y1, track_row.bbox_x2, track_row.bbox_y2],
                        score=track_row.score,
                        class_id=track_row.class_id,
                    )
                    for track_row in track_rows
                ],
            )
        )

    resolved_version_id = frame_rows[0].analysis_result_version_id if frame_rows else effective_version_id
    version = db.get(AnalysisResultVersion, resolved_version_id) if resolved_version_id is not None else None

    frame_width, frame_height = _probe_video_resolution_for_camera(camera_id)

    return ResultOverlayRead(
        camera_id=camera_id,
        result_version_id=resolved_version_id,
        result_version_slug=version.slug if version is not None else None,
        dataset_slug=frame_rows[0].dataset_slug if frame_rows else None,
        frame_width=frame_width,
        frame_height=frame_height,
        frames=frames,
        alignment_warning_count_total=sum(1 for frame in frame_rows if frame.alignment_status == "unaligned"),
    )


def query_camera_result_coverage(
    db: Session,
    camera_id: int,
    *,
    start: datetime,
    end: datetime,
    result_version_id: int | None = None,
    stream_session_id: int | None = None,
) -> ResultCoverageRead:
    """Return result coverage counters for a camera/time window."""

    effective_version_id = _resolve_effective_version_id_for_camera(
        db,
        camera_id,
        result_version_id=result_version_id,
        start=start,
        end=end,
    )
    frame_filters = [
        FrameResult.camera_id == camera_id,
        FrameResult.absolute_timestamp >= start,
        FrameResult.absolute_timestamp <= end,
    ]
    if effective_version_id is not None:
        frame_filters.append(FrameResult.analysis_result_version_id == effective_version_id)
    if stream_session_id is not None:
        frame_filters.append(FrameResult.stream_session_id == stream_session_id)

    aggregate = db.execute(
        select(
            func.min(FrameResult.absolute_timestamp),
            func.max(FrameResult.absolute_timestamp),
            func.count(FrameResult.id),
            func.sum(case((FrameResult.alignment_status == "aligned", 1), else_=0)),
            func.sum(case((FrameResult.alignment_status == "unaligned", 1), else_=0)),
            func.min(FrameResult.analysis_result_version_id),
            func.min(FrameResult.dataset_slug),
        ).where(*frame_filters)
    ).one()

    first_frame_timestamp, last_frame_timestamp, frame_count, aligned_count, unaligned_count, resolved_version_id, dataset_slug = aggregate
    resolved_version_id = resolved_version_id or effective_version_id
    version = db.get(AnalysisResultVersion, resolved_version_id) if resolved_version_id is not None else None

    return ResultCoverageRead(
        camera_id=camera_id,
        result_version_id=resolved_version_id,
        result_version_slug=version.slug if version is not None else None,
        dataset_slug=dataset_slug,
        window_start=start,
        window_end=end,
        first_frame_timestamp=_ensure_utc_timestamp(first_frame_timestamp),
        last_frame_timestamp=_ensure_utc_timestamp(last_frame_timestamp),
        frame_count=int(frame_count or 0),
        aligned_frame_count=int(aligned_count or 0),
        unaligned_frame_count=int(unaligned_count or 0),
    )


__all__ = [
    "ResultIngestConflictError",
    "ensure_analysis_result_version",
    "ingest_result_batch",
    "list_camera_result_statuses",
    "query_camera_result_coverage",
    "query_camera_result_overlay",
]
