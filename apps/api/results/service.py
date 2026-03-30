from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Mapping

from sqlalchemy import asc, desc, func, select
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


def ensure_analysis_result_version(db: Session, source_type: str) -> AnalysisResultVersion:
    """Return the default analysis-result version row for the given source type."""

    existing = db.scalar(select(AnalysisResultVersion).where(AnalysisResultVersion.slug == source_type))
    if existing is not None:
        return existing

    version = AnalysisResultVersion(
        slug=source_type,
        source_type=source_type,
        display_name=source_type.replace("_", " ").title(),
        is_active=True,
    )
    db.add(version)
    db.flush()
    return version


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
    return (
        db.scalar(
            select(RecordingSegment.id).where(
                RecordingSegment.camera_id == camera_id,
                RecordingSegment.stream_session_id == stream_session_id,
                RecordingSegment.start_timestamp <= absolute_timestamp,
                RecordingSegment.end_timestamp >= absolute_timestamp,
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
        existing = db.scalar(
            select(TrackPoint.id).where(
                TrackPoint.analysis_result_version_id == version_id,
                TrackPoint.camera_id == camera_id,
                TrackPoint.stream_session_id == stream_session_id,
                TrackPoint.track_id == point.track_id,
                TrackPoint.absolute_timestamp == absolute_timestamp,
            )
        )
        if existing is not None:
            continue
        db.add(
            TrackPoint(
                analysis_result_version_id=version_id,
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                track_id=point.track_id,
                absolute_timestamp=absolute_timestamp,
                anchor_x=point.anchor_x,
                anchor_y=point.anchor_y,
            )
        )


def ingest_result_batch(db: Session, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
    """Persist a versioned analysis result batch with batch and record idempotency."""

    try:
        version = ensure_analysis_result_version(db, payload.result_source_type)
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

        _validate_frame_ordering(payload.frames)

        checksum = _checksum(payload)
        existing_batch = db.scalar(
            select(ResultIngestBatch).where(
                ResultIngestBatch.analysis_result_version_id == version.id,
                ResultIngestBatch.camera_id == payload.camera_id,
                ResultIngestBatch.stream_session_id == payload.stream_session_id,
                ResultIngestBatch.batch_sequence == payload.batch_sequence,
            )
        )
        if existing_batch is not None:
            if existing_batch.payload_checksum != checksum:
                raise ResultIngestConflictError(
                    f"Batch sequence {payload.batch_sequence} conflicts with an existing checksum"
                )
            existing_batch.duplicate_delivery_count += 1
            existing_batch.last_received_at = datetime.now(UTC)
            db.commit()
            db.refresh(existing_batch)
            return ResultIngestBatchRead(
                camera_id=existing_batch.camera_id,
                stream_session_id=existing_batch.stream_session_id,
                result_version_id=version.id,
                result_version_slug=version.slug,
                dataset_slug=existing_batch.dataset_slug,
                batch_sequence=existing_batch.batch_sequence,
                status="duplicate_ignored",
                duplicate_frame_count=existing_batch.duplicate_frame_count,
                duplicate_delivery_count=existing_batch.duplicate_delivery_count,
                alignment_warning_count=existing_batch.alignment_warning_count,
                last_received_at=existing_batch.last_received_at,
            )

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
            last_received_at=datetime.now(UTC),
        )
        db.add(batch)
        db.flush()

        for frame in payload.frames:
            absolute_timestamp = _absolute_timestamp(payload, frame)
            existing_frame = db.scalar(
                select(FrameResult.id).where(
                    FrameResult.analysis_result_version_id == version.id,
                    FrameResult.camera_id == payload.camera_id,
                    FrameResult.stream_session_id == payload.stream_session_id,
                    FrameResult.absolute_timestamp == absolute_timestamp,
                    FrameResult.source_frame_index == frame.frame_index,
                )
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
            db.add(frame_row)
            db.flush()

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

        db.commit()
        db.refresh(batch)
        return ResultIngestBatchRead(
            camera_id=batch.camera_id,
            stream_session_id=batch.stream_session_id,
            result_version_id=version.id,
            result_version_slug=version.slug,
            dataset_slug=batch.dataset_slug,
            batch_sequence=batch.batch_sequence,
            status=batch.status,
            duplicate_frame_count=batch.duplicate_frame_count,
            duplicate_delivery_count=batch.duplicate_delivery_count,
            alignment_warning_count=batch.alignment_warning_count,
            last_received_at=batch.last_received_at,
        )
    except Exception:
        db.rollback()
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
        batch_filters = [ResultIngestBatch.camera_id == camera_id]
        frame_filters = [FrameResult.camera_id == camera_id]
        if result_version_id is not None:
            batch_filters.append(ResultIngestBatch.analysis_result_version_id == result_version_id)
            frame_filters.append(FrameResult.analysis_result_version_id == result_version_id)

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
        version = (
            db.get(AnalysisResultVersion, latest_batch.analysis_result_version_id) if latest_batch is not None else None
        )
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
                result_version_id=latest_batch.analysis_result_version_id if latest_batch is not None else None,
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

    frame_filters = [
        FrameResult.camera_id == camera_id,
        FrameResult.absolute_timestamp >= start,
        FrameResult.absolute_timestamp <= end,
    ]
    if result_version_id is not None:
        frame_filters.append(FrameResult.analysis_result_version_id == result_version_id)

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

    resolved_version_id = frame_rows[0].analysis_result_version_id if frame_rows else result_version_id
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
