from __future__ import annotations

import cv2
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Float, and_, asc, cast, desc, func, or_, select
from sqlalchemy.orm import Session

from apps.api.db.models import (
    AnalysisJob,
    AnalysisResultVersion,
    Camera,
    FrameResult,
    RecordingSegment,
    TrackObservation,
    TrackPoint,
)
from apps.api.history.export_rendering import SNAPSHOT_ANCHOR_FRAME_TOLERANCE, select_nearest_history_frame
from apps.api.history.schemas import (
    HistoryTrackDetailRead,
    HistoryTrackHandoffRead,
    HistoryTrackSummaryState,
    HistoryTrackRepresentativeFrameRead,
    HistoryTrackSearchItemRead,
    HistoryTrackSearchRead,
    HistoryTrackTrajectorySummaryRead,
)
from apps.api.settings import get_settings

HANDOFF_REPLAY_SEARCH_PADDING = timedelta(seconds=5)


class InvalidTrackKeyError(ValueError):
    """Raised when the stable history-domain track key syntax is malformed."""


@dataclass(frozen=True)
class TrackIdentity:
    result_version_id: int
    camera_id: int
    stream_session_id: int
    track_id: int
    window_start_ms: int | None = None
    window_end_ms: int | None = None


@dataclass(frozen=True)
class TrackObservationSnapshot:
    absolute_timestamp: datetime
    alignment_status: str
    bbox_x1: float
    bbox_y1: float
    bbox_x2: float
    bbox_y2: float
    score: float
    anchor_x: float | None
    anchor_y: float | None


def encode_track_key(identity: TrackIdentity) -> str:
    """Encode a stable track identity for the history domain."""

    base_key = f"{identity.result_version_id}:{identity.camera_id}:{identity.stream_session_id}:{identity.track_id}"
    if identity.window_start_ms is None or identity.window_end_ms is None:
        return base_key
    return f"{base_key}:{identity.window_start_ms}:{identity.window_end_ms}"


def decode_track_key(track_key: str) -> TrackIdentity:
    """Decode the stable history-domain track identity key."""

    tokens = track_key.split(":")
    if len(tokens) not in {4, 6}:
        raise InvalidTrackKeyError("Track key is invalid")
    try:
        result_version_id, camera_id, stream_session_id, track_id = (int(token) for token in tokens[:4])
        window_start_ms = int(tokens[4]) if len(tokens) == 6 else None
        window_end_ms = int(tokens[5]) if len(tokens) == 6 else None
    except ValueError as error:
        raise InvalidTrackKeyError("Track key is invalid") from error
    if window_start_ms is not None and window_end_ms is not None and window_start_ms >= window_end_ms:
        raise InvalidTrackKeyError("Track key window is invalid")
    return TrackIdentity(
        result_version_id=result_version_id,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        track_id=track_id,
        window_start_ms=window_start_ms,
        window_end_ms=window_end_ms,
    )


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _epoch_ms(value: datetime) -> int:
    return int(round(_normalize_utc(value).timestamp() * 1000))


def _datetime_from_epoch_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=UTC)


def _require_existing_cameras(db: Session, *, camera_ids: list[int]) -> list[int]:
    resolved_camera_ids = list(dict.fromkeys(camera_ids))
    existing_camera_ids = set(db.scalars(select(Camera.id).where(Camera.id.in_(resolved_camera_ids))).all())
    missing_camera_ids = [camera_id for camera_id in resolved_camera_ids if camera_id not in existing_camera_ids]
    if missing_camera_ids:
        invalid_tokens = ", ".join(str(camera_id) for camera_id in missing_camera_ids)
        if len(missing_camera_ids) == 1:
            raise ValueError(f"Requested history camera {invalid_tokens} is not available")
        raise ValueError(f"Requested history cameras {invalid_tokens} are not available")
    return resolved_camera_ids


def _job_matches_context(
    job: AnalysisJob,
    *,
    camera_ids: list[int],
    window_start: datetime,
    window_end: datetime,
) -> bool:
    requested_camera_ids = set(int(camera_id) for camera_id in (job.requested_camera_ids or []))
    if requested_camera_ids.isdisjoint(camera_ids):
        return False
    return _normalize_utc(job.window_start) < window_end and _normalize_utc(job.window_end) > window_start


def _coverage_state_for_version(
    db: Session,
    *,
    version: AnalysisResultVersion,
    camera_ids: list[int],
    window_start: datetime,
    window_end: datetime,
) -> str:
    frame_count = int(
        db.scalar(
            select(func.count(FrameResult.id)).where(
                FrameResult.analysis_result_version_id == version.id,
                FrameResult.camera_id.in_(camera_ids),
                FrameResult.absolute_timestamp >= window_start,
                FrameResult.absolute_timestamp <= window_end,
            )
        )
        or 0
    )
    has_queued = False
    has_processing = False
    has_failed = False
    jobs = db.scalars(
        select(AnalysisJob)
        .where(AnalysisJob.target_result_version_id == version.id)
        .order_by(desc(AnalysisJob.created_at), desc(AnalysisJob.id))
    ).all()
    for job in jobs:
        if not _job_matches_context(
            job,
            camera_ids=camera_ids,
            window_start=window_start,
            window_end=window_end,
        ):
            continue
        if job.status == "queued":
            has_queued = True
        elif job.status == "processing":
            has_processing = True
        elif job.status == "failed":
            has_failed = True

    if has_queued or has_processing:
        return "incomplete"
    if has_failed:
        return "degraded"
    if frame_count == 0:
        return "no_coverage" if version.is_active else "incomplete"
    if version.is_active:
        return "covered"
    return "incomplete"


def _recording_session_ids_for_window(
    db: Session,
    *,
    camera_ids: list[int],
    window_start: datetime,
    window_end: datetime,
) -> dict[int, set[int]]:
    """Return finalized recording stream sessions that overlap the requested window."""

    rows = db.execute(
        select(
            RecordingSegment.camera_id,
            RecordingSegment.stream_session_id,
        )
        .where(
            RecordingSegment.camera_id.in_(camera_ids),
            RecordingSegment.start_timestamp < window_end,
            RecordingSegment.end_timestamp > window_start,
            RecordingSegment.status == "finalized",
            RecordingSegment.integrity_flag == "ok",
        )
        .group_by(RecordingSegment.camera_id, RecordingSegment.stream_session_id)
    ).all()
    session_ids_by_camera: dict[int, set[int]] = {camera_id: set() for camera_id in camera_ids}
    for camera_id, stream_session_id in rows:
        session_ids_by_camera.setdefault(int(camera_id), set()).add(int(stream_session_id))
    return session_ids_by_camera


def _recording_window_filter(
    *,
    session_ids_by_camera: dict[int, set[int]],
):
    clauses = [
        and_(
            FrameResult.camera_id == camera_id,
            FrameResult.stream_session_id.in_(stream_session_ids),
        )
        for camera_id, stream_session_ids in session_ids_by_camera.items()
        if stream_session_ids
    ]
    if not clauses:
        return None
    return or_(*clauses)


def _representative_frame_preview_url(*, track_key: str, frame_index: int) -> str:
    return f"{get_settings().api_prefix}/history/tracks/{track_key}/representative-frames/{frame_index}/preview"


def _segment_replay_anchor(segment: RecordingSegment, *, preferred_anchor_at: datetime) -> datetime:
    normalized_start = _normalize_utc(segment.start_timestamp)
    normalized_end = _normalize_utc(segment.end_timestamp)
    normalized_preferred = _normalize_utc(preferred_anchor_at)
    if normalized_start <= normalized_preferred < normalized_end:
        return normalized_preferred

    frame_step_seconds = 1.0 / max(float(segment.fps), 1e-6)
    last_valid_anchor = max(normalized_end - timedelta(seconds=frame_step_seconds), normalized_start)
    if normalized_preferred < normalized_start:
        return normalized_start
    return last_valid_anchor


def _resolve_history_handoff_anchor(
    db: Session,
    *,
    camera_id: int,
    observed_timestamps: list[datetime],
    preferred_anchor_at: datetime,
) -> tuple[datetime, str]:
    normalized_preferred = _normalize_utc(preferred_anchor_at)
    normalized_observed = [_normalize_utc(timestamp) for timestamp in observed_timestamps]
    if not normalized_observed:
        raise ValueError("Track identity not found")
    search_start = min(normalized_observed) - HANDOFF_REPLAY_SEARCH_PADDING
    search_end = max(normalized_observed) + HANDOFF_REPLAY_SEARCH_PADDING
    segments = db.scalars(
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.start_timestamp < search_end,
            RecordingSegment.end_timestamp > search_start,
            RecordingSegment.status == "finalized",
            RecordingSegment.integrity_flag == "ok",
        )
        .order_by(asc(RecordingSegment.start_timestamp), asc(RecordingSegment.segment_index), asc(RecordingSegment.id))
    ).all()
    if segments:
        nearest_replay_anchor = min(
            (_segment_replay_anchor(segment, preferred_anchor_at=normalized_preferred) for segment in segments),
            key=lambda timestamp: abs((timestamp - normalized_preferred).total_seconds()),
        )
        if nearest_replay_anchor == normalized_preferred:
            return normalized_preferred, "exact"
        return nearest_replay_anchor, "clamped"

    if normalized_preferred in normalized_observed:
        return normalized_preferred, "exact"

    nearest_observed = min(
        normalized_observed,
        key=lambda timestamp: abs((timestamp - normalized_preferred).total_seconds()),
    )
    return nearest_observed, "clamped"


def _normalize_anchor(anchor: list[float], *, camera: Camera) -> list[float]:
    frame_width = max(float(camera.frame_width or 1280.0), 1.0)
    frame_height = max(float(camera.frame_height or 720.0), 1.0)
    return [
        min(max(anchor[0] / frame_width, 0.0), 1.0),
        min(max(anchor[1] / frame_height, 0.0), 1.0),
    ]


def _anchor_from_row(row: object, *, camera: Camera) -> list[float]:
    if row.anchor_x is not None and row.anchor_y is not None:
        return _normalize_anchor([float(row.anchor_x), float(row.anchor_y)], camera=camera)
    return _normalize_anchor([
        float(row.bbox_x1 + row.bbox_x2) / 2.0,
        float(row.bbox_y1 + row.bbox_y2) / 2.0,
    ], camera=camera)


def _track_duration_seconds_expression(db: Session):
    max_timestamp = func.max(FrameResult.absolute_timestamp)
    min_timestamp = func.min(FrameResult.absolute_timestamp)
    dialect_name = "" if db.bind is None else db.bind.dialect.name
    if dialect_name == "sqlite":
        max_epoch_seconds = cast(func.strftime("%s", max_timestamp), Float) + (
            cast(func.strftime("%f", max_timestamp), Float) - cast(func.strftime("%S", max_timestamp), Float)
        )
        min_epoch_seconds = cast(func.strftime("%s", min_timestamp), Float) + (
            cast(func.strftime("%f", min_timestamp), Float) - cast(func.strftime("%S", min_timestamp), Float)
        )
        return (max_epoch_seconds - min_epoch_seconds).label("duration_seconds")
    return func.extract("epoch", max_timestamp - min_timestamp).label("duration_seconds")


def _representative_row_indexes(row_count: int) -> list[int]:
    if row_count <= 0:
        return []
    frame_limit = min(get_settings().analysis_track_detail_frame_limit, row_count)
    if frame_limit == 1:
        return [0]
    indexes = {
        int(round(((row_count - 1) * position) / (frame_limit - 1)))
        for position in range(frame_limit)
    }
    return sorted(indexes)


def _load_track_rows(
    db: Session,
    *,
    identity: TrackIdentity,
) -> list[TrackObservationSnapshot]:
    filters = [
        FrameResult.analysis_result_version_id == identity.result_version_id,
        FrameResult.camera_id == identity.camera_id,
        FrameResult.stream_session_id == identity.stream_session_id,
        TrackObservation.track_id == identity.track_id,
    ]
    if identity.window_start_ms is not None and identity.window_end_ms is not None:
        filters.extend(
            [
                FrameResult.absolute_timestamp >= _datetime_from_epoch_ms(identity.window_start_ms),
                FrameResult.absolute_timestamp < _datetime_from_epoch_ms(identity.window_end_ms),
            ]
        )

    rows = db.execute(
        select(
            FrameResult.absolute_timestamp.label("absolute_timestamp"),
            FrameResult.alignment_status.label("alignment_status"),
            TrackObservation.bbox_x1.label("bbox_x1"),
            TrackObservation.bbox_y1.label("bbox_y1"),
            TrackObservation.bbox_x2.label("bbox_x2"),
            TrackObservation.bbox_y2.label("bbox_y2"),
            TrackObservation.score.label("score"),
            TrackPoint.anchor_x.label("anchor_x"),
            TrackPoint.anchor_y.label("anchor_y"),
        )
        .join(TrackObservation, TrackObservation.frame_result_id == FrameResult.id)
        .outerjoin(
            TrackPoint,
            and_(
                TrackPoint.analysis_result_version_id == FrameResult.analysis_result_version_id,
                TrackPoint.camera_id == FrameResult.camera_id,
                TrackPoint.stream_session_id == FrameResult.stream_session_id,
                TrackPoint.track_id == TrackObservation.track_id,
                TrackPoint.absolute_timestamp == FrameResult.absolute_timestamp,
            ),
        )
        .where(*filters)
        .order_by(asc(FrameResult.absolute_timestamp), asc(FrameResult.id), asc(TrackObservation.id))
    ).all()
    return [
        TrackObservationSnapshot(
            absolute_timestamp=row.absolute_timestamp,
            alignment_status=str(row.alignment_status),
            bbox_x1=float(row.bbox_x1),
            bbox_y1=float(row.bbox_y1),
            bbox_x2=float(row.bbox_x2),
            bbox_y2=float(row.bbox_y2),
            score=float(row.score),
            anchor_x=None if row.anchor_x is None else float(row.anchor_x),
            anchor_y=None if row.anchor_y is None else float(row.anchor_y),
        )
        for row in rows
    ]


def _resolve_track_context(
    db: Session,
    *,
    track_key: str,
) -> tuple[TrackIdentity, AnalysisResultVersion, Camera, list[TrackObservationSnapshot]]:
    identity = decode_track_key(track_key)
    version = db.get(AnalysisResultVersion, identity.result_version_id)
    if version is None:
        raise ValueError(f"Requested history result version {identity.result_version_id} does not exist")

    rows = _load_track_rows(db, identity=identity)
    if not rows:
        raise ValueError(f"Track identity '{track_key}' does not exist")

    camera = db.get(Camera, identity.camera_id)
    if camera is None:
        raise ValueError(f"Track identity '{track_key}' references camera {identity.camera_id} that does not exist")
    return identity, version, camera, rows


def _representative_rows(rows: list[TrackObservationSnapshot]) -> list[TrackObservationSnapshot]:
    return [rows[index] for index in _representative_row_indexes(len(rows))]


def search_history_tracks(
    db: Session,
    *,
    camera_ids: list[int],
    window_start: datetime,
    window_end: datetime,
    result_version_id: int,
    min_duration_seconds: float,
    summary_state: HistoryTrackSummaryState | None,
    limit: int,
    offset: int,
) -> HistoryTrackSearchRead:
    """Search stable historical track identities inside the selected history context."""

    resolved_camera_ids = _require_existing_cameras(db, camera_ids=camera_ids)
    normalized_window_start = _normalize_utc(window_start)
    normalized_window_end = _normalize_utc(window_end)
    version = db.get(AnalysisResultVersion, result_version_id)
    if version is None:
        raise ValueError(f"Requested history result version {result_version_id} does not exist")

    coverage_state = _coverage_state_for_version(
        db,
        version=version,
        camera_ids=resolved_camera_ids,
        window_start=normalized_window_start,
        window_end=normalized_window_end,
    )
    if coverage_state != "covered":
        return HistoryTrackSearchRead(items=[], total=0, coverage_state=coverage_state)

    session_ids_by_camera = _recording_session_ids_for_window(
        db,
        camera_ids=resolved_camera_ids,
        window_start=normalized_window_start,
        window_end=normalized_window_end,
    )
    recording_filter = _recording_window_filter(session_ids_by_camera=session_ids_by_camera)
    if recording_filter is None:
        return HistoryTrackSearchRead(items=[], total=0, coverage_state="no_coverage")

    grouped_tracks = (
        select(
            FrameResult.analysis_result_version_id.label("result_version_id"),
            FrameResult.camera_id.label("camera_id"),
            FrameResult.stream_session_id.label("stream_session_id"),
            TrackObservation.track_id.label("track_id"),
            func.min(FrameResult.absolute_timestamp).label("start_timestamp"),
            func.max(FrameResult.absolute_timestamp).label("end_timestamp"),
            func.count(TrackObservation.id).label("observation_count"),
            func.max(TrackObservation.score).label("max_score"),
            _track_duration_seconds_expression(db),
        )
        .join(TrackObservation, TrackObservation.frame_result_id == FrameResult.id)
        .where(
            FrameResult.analysis_result_version_id == result_version_id,
            FrameResult.camera_id.in_(resolved_camera_ids),
            FrameResult.absolute_timestamp >= normalized_window_start,
            FrameResult.absolute_timestamp < normalized_window_end,
            recording_filter,
        )
        .group_by(
            FrameResult.analysis_result_version_id,
            FrameResult.camera_id,
            FrameResult.stream_session_id,
            TrackObservation.track_id,
        )
    ).subquery()

    filtered_tracks = select(grouped_tracks).where(grouped_tracks.c.duration_seconds >= float(min_duration_seconds))

    total = int(db.scalar(select(func.count()).select_from(filtered_tracks.subquery())) or 0)
    rows = db.execute(
        filtered_tracks.order_by(
            desc(grouped_tracks.c.end_timestamp),
            asc(grouped_tracks.c.camera_id),
            asc(grouped_tracks.c.stream_session_id),
            asc(grouped_tracks.c.track_id),
        )
        .limit(limit)
        .offset(offset)
    ).all()

    items: list[HistoryTrackSearchItemRead] = []
    for row in rows:
        start_timestamp = _normalize_utc(row.start_timestamp)
        end_timestamp = _normalize_utc(row.end_timestamp)
        duration_seconds = max(float(row.duration_seconds or 0.0), 0.0)
        identity = TrackIdentity(
            result_version_id=int(row.result_version_id),
            camera_id=int(row.camera_id),
            stream_session_id=int(row.stream_session_id),
            track_id=int(row.track_id),
            window_start_ms=_epoch_ms(normalized_window_start),
            window_end_ms=_epoch_ms(normalized_window_end),
        )
        items.append(
            HistoryTrackSearchItemRead(
                track_key=encode_track_key(identity),
                camera_id=identity.camera_id,
                stream_session_id=identity.stream_session_id,
                track_id=identity.track_id,
                result_version_id=identity.result_version_id,
                result_version_slug=version.slug,
                start_timestamp=start_timestamp,
                end_timestamp=end_timestamp,
                duration_seconds=duration_seconds,
                observation_count=int(row.observation_count or 0),
                state_summary="tracked",
                max_score=float(row.max_score or 0.0),
            )
        )

    return HistoryTrackSearchRead(
        items=items,
        total=total,
        coverage_state="covered",
    )


def get_history_track_detail(db: Session, *, track_key: str) -> HistoryTrackDetailRead:
    """Load a lightweight track detail view for a stable history-domain track identity."""

    identity, version, camera, rows = _resolve_track_context(db, track_key=track_key)

    start_timestamp = _normalize_utc(rows[0].absolute_timestamp)
    end_timestamp = _normalize_utc(rows[-1].absolute_timestamp)
    preferred_anchor_at = start_timestamp + ((end_timestamp - start_timestamp) / 2)
    history_anchor, anchor_state = _resolve_history_handoff_anchor(
        db,
        camera_id=identity.camera_id,
        observed_timestamps=[row.absolute_timestamp for row in rows],
        preferred_anchor_at=preferred_anchor_at,
    )
    representative_rows = _representative_rows(rows)

    return HistoryTrackDetailRead(
        track_key=track_key,
        camera_id=identity.camera_id,
        camera_display_name=camera.name,
        stream_session_id=identity.stream_session_id,
        track_id=identity.track_id,
        result_version_id=identity.result_version_id,
        result_version_slug=version.slug,
        start_timestamp=start_timestamp,
        end_timestamp=end_timestamp,
        duration_seconds=max((end_timestamp - start_timestamp).total_seconds(), 0.0),
        observation_count=len(rows),
        state_summary="tracked",
        trajectory_summary=HistoryTrackTrajectorySummaryRead(
            dominant_state="tracked",
            start_anchor=_anchor_from_row(rows[0], camera=camera),
            end_anchor=_anchor_from_row(rows[-1], camera=camera),
        ),
        representative_frames=[
            HistoryTrackRepresentativeFrameRead(
                frame_index=index,
                absolute_timestamp=_normalize_utc(row.absolute_timestamp),
                bbox=[
                    row.bbox_x1,
                    row.bbox_y1,
                    row.bbox_x2,
                    row.bbox_y2,
                ],
                score=row.score,
                alignment_status=row.alignment_status,
                preview_image_url=_representative_frame_preview_url(track_key=track_key, frame_index=index),
            )
            for index, row in enumerate(representative_rows)
        ],
        history_handoff=HistoryTrackHandoffRead(
            camera_id=identity.camera_id,
            anchor_at=history_anchor,
            anchor_state=anchor_state,
            result_version_id=identity.result_version_id,
            track_key=track_key,
        ),
    )


def get_history_track_preview_image(
    db: Session,
    *,
    track_key: str,
    frame_index: int,
) -> bytes:
    identity, _version, _camera, rows = _resolve_track_context(db, track_key=track_key)
    representative_rows = _representative_rows(rows)
    if frame_index < 0 or frame_index >= len(representative_rows):
        raise ValueError(f"Representative frame {frame_index} does not exist for track '{track_key}'")

    selected_row = representative_rows[frame_index]
    frame_source = select_nearest_history_frame(
        db,
        camera_id=identity.camera_id,
        anchor_at=selected_row.absolute_timestamp,
        window_start=selected_row.absolute_timestamp - SNAPSHOT_ANCHOR_FRAME_TOLERANCE,
        window_end=selected_row.absolute_timestamp + SNAPSHOT_ANCHOR_FRAME_TOLERANCE,
        tolerance=SNAPSHOT_ANCHOR_FRAME_TOLERANCE,
    )
    if frame_source is None:
        raise ValueError(f"Representative frame {frame_index} is not available for track '{track_key}'")

    image = cv2.imread(str(frame_source.path))
    if image is None:
        raise RuntimeError(f"Failed to read representative frame source {frame_source.path}")

    x1, y1, x2, y2 = [
        int(round(value))
        for value in (
            selected_row.bbox_x1,
            selected_row.bbox_y1,
            selected_row.bbox_x2,
            selected_row.bbox_y2,
        )
    ]
    cv2.rectangle(image, (x1, y1), (x2, y2), (0, 220, 255), 2)
    cv2.putText(
        image,
        f"#{identity.track_id}",
        (x1, max(18, y1 - 6)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (0, 220, 255),
        1,
        cv2.LINE_AA,
    )

    encoded, image_buffer = cv2.imencode(".jpg", image)
    if encoded is not True:
        raise RuntimeError(f"Failed to encode representative frame preview for track '{track_key}'")
    return bytes(image_buffer.tobytes())
