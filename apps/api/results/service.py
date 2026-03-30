from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Mapping

from sqlalchemy import and_, asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.db.models import Camera, RecordingSegment, StreamSession
from apps.api.db.models.results import (
    AnalysisResultVersion,
    FrameResult,
    ResultIngestBatch,
    TrackObservation,
    TrackPoint,
)
from apps.api.results.schemas import (
    CameraResultStatusRead,
    ResultFrameIngest,
    ResultIngestBatchCreate,
    ResultIngestBatchRead,
    ResultOverlayFrameRead,
    ResultOverlayRead,
    ResultOverlayTrackRead,
    ResultTrackPointIngest,
)


class ResultIngestConflictError(ValueError):
    """Raised when an ingest batch conflicts with existing persisted state."""


CANONICAL_REALTIME_RESULT_VERSION_SLUG = "realtime"
ALIGNMENT_GRACE_PERIOD = timedelta(milliseconds=250)


def _result_version_slug(source_type: str, result_version_slug: str | None = None) -> str:
    return result_version_slug or source_type


def _find_result_version(db: Session, result_version_slug: str) -> AnalysisResultVersion | None:
    return db.scalar(select(AnalysisResultVersion).where(AnalysisResultVersion.slug == result_version_slug))


def _insert_result_version_row(db: Session, version: AnalysisResultVersion) -> AnalysisResultVersion:
    with db.begin_nested():
        db.add(version)
        db.flush()
    return version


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
        json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _absolute_timestamp(payload: ResultIngestBatchCreate, frame: ResultFrameIngest) -> datetime:
    return payload.dataset_started_at + timedelta(milliseconds=payload.channel_offset_ms + frame.frame_timestamp_ms)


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
    with db.begin_nested():
        db.add(batch)
        db.flush()
    return batch


def _insert_frame_row(db: Session, frame_row: FrameResult) -> FrameResult:
    with db.begin_nested():
        db.add(frame_row)
        db.flush()
    return frame_row


def _insert_track_point_row(db: Session, point_row: TrackPoint) -> TrackPoint:
    with db.begin_nested():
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
        last_received_at=batch.last_received_at,
    )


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


def ingest_result_batch(db: Session, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
    """Persist a versioned analysis result batch with batch and record idempotency."""

    checksum = _checksum(payload)
    batch_id: int | None = None
    inserted_new_batch = False
    try:
        with db.begin():
            version = ensure_analysis_result_version(db, payload.result_source_type, payload.result_version_slug)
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
            if stream_session.status == "stopped" or stream_session.stopped_at is not None:
                raise ResultIngestConflictError(
                    f"Stream session {payload.stream_session_id} is not active for result ingest"
                )
            existing_batch = _find_batch(
                db,
                version_id=version.id,
                camera_id=payload.camera_id,
                stream_session_id=payload.stream_session_id,
                batch_sequence=payload.batch_sequence,
            )
            if existing_batch is not None:
                if existing_batch.payload_checksum != checksum:
                    raise ResultIngestConflictError(
                        f"Batch sequence {payload.batch_sequence} conflicts with an existing checksum"
                    )
                existing_batch.duplicate_delivery_count += 1
                existing_batch.last_received_at = datetime.now(UTC)
                return _build_ingest_batch_read(
                    existing_batch,
                    result_version_slug=version.slug,
                    status="duplicate_ignored",
                )

            _validate_frame_ordering(payload.frames)
            received_at = datetime.now(UTC)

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
                alignment_warning_count=0,
                status="accepted",
                last_received_at=received_at,
            )
            try:
                _insert_batch_row(db, batch)
                batch_id = batch.id
                inserted_new_batch = True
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
                existing_batch.last_received_at = received_at
                return _build_ingest_batch_read(
                    existing_batch,
                    result_version_slug=version.slug,
                    status="duplicate_ignored",
                )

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

            return _build_ingest_batch_read(batch, result_version_slug=version.slug)
    except Exception:
        db.rollback()
        if inserted_new_batch and batch_id is not None:
            with db.begin():
                persisted_batch = db.get(ResultIngestBatch, batch_id)
                if persisted_batch is not None:
                    db.delete(persisted_batch)
        raise


def list_camera_result_statuses(
    db: Session,
    camera_ids: list[int],
    runtime_snapshots: Mapping[int, object],
    *,
    result_version_id: int | None = None,
) -> list[CameraResultStatusRead]:
    """Aggregate latest result-ingest status for each camera."""

    statuses: list[CameraResultStatusRead] = []
    for camera_id in camera_ids:
        effective_version_id = _resolve_effective_version_id_for_camera(
            db,
            camera_id,
            result_version_id=result_version_id,
        )
        batch_filters = [ResultIngestBatch.camera_id == camera_id]
        frame_filters = [FrameResult.camera_id == camera_id]
        if effective_version_id is not None:
            batch_filters.append(ResultIngestBatch.analysis_result_version_id == effective_version_id)
            frame_filters.append(FrameResult.analysis_result_version_id == effective_version_id)

        latest_batch = db.scalar(
            select(ResultIngestBatch).where(*batch_filters).order_by(
                desc(ResultIngestBatch.last_received_at),
                desc(ResultIngestBatch.id),
            )
        )
        latest_frame = db.scalar(
            select(FrameResult).where(*frame_filters).order_by(
                desc(FrameResult.absolute_timestamp),
                desc(FrameResult.id),
            )
        )
        resolved_version_id = latest_batch.analysis_result_version_id if latest_batch is not None else effective_version_id
        version = db.get(AnalysisResultVersion, resolved_version_id) if resolved_version_id is not None else None
        duplicate_delivery_count_total = db.scalar(
            select(func.coalesce(func.sum(ResultIngestBatch.duplicate_delivery_count), 0)).where(*batch_filters)
        )
        alignment_warning_count_total = db.scalar(
            select(func.coalesce(func.sum(ResultIngestBatch.alignment_warning_count), 0)).where(*batch_filters)
        )
        runtime_snapshot = runtime_snapshots.get(camera_id)
        runtime_dataset_slug = getattr(runtime_snapshot, "dataset_slug", None)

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
                last_successful_ingest_at=latest_batch.last_received_at if latest_batch is not None else None,
                latest_frame_timestamp=latest_frame.absolute_timestamp if latest_frame is not None else None,
                duplicate_delivery_count_total=int(duplicate_delivery_count_total or 0),
                alignment_warning_count_total=int(alignment_warning_count_total or 0),
                latest_error=getattr(runtime_snapshot, "last_publish_error", None),
            )
        )

    return statuses


def query_camera_result_overlay(
    db: Session,
    camera_id: int,
    *,
    start: datetime,
    end: datetime,
    result_version_id: int | None = None,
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

    frame_rows = db.scalars(
        select(FrameResult).where(*frame_filters).order_by(asc(FrameResult.absolute_timestamp), asc(FrameResult.id))
    ).all()

    frames: list[ResultOverlayFrameRead] = []
    for frame_row in frame_rows:
        track_rows = db.scalars(
            select(TrackObservation)
            .where(TrackObservation.frame_result_id == frame_row.id)
            .order_by(asc(TrackObservation.track_id), asc(TrackObservation.id))
        ).all()
        frames.append(
            ResultOverlayFrameRead(
                id=frame_row.id,
                absolute_timestamp=frame_row.absolute_timestamp,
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

    return ResultOverlayRead(
        camera_id=camera_id,
        result_version_id=resolved_version_id,
        result_version_slug=version.slug if version is not None else None,
        dataset_slug=frame_rows[0].dataset_slug if frame_rows else None,
        frames=frames,
        alignment_warning_count_total=sum(1 for frame in frame_rows if frame.alignment_status == "unaligned"),
    )


__all__ = [
    "ResultIngestConflictError",
    "ensure_analysis_result_version",
    "ingest_result_batch",
    "list_camera_result_statuses",
    "query_camera_result_overlay",
]
