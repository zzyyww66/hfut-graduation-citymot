from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import and_, asc, desc, func, select
from sqlalchemy.orm import Session

from apps.api.db.models import AnalysisJob, AnalysisResultVersion, Camera, FrameResult, TrackObservation, TrackPoint
from apps.api.history.schemas import (
    HistoryTrackDetailRead,
    HistoryTrackHandoffRead,
    HistoryTrackRepresentativeFrameRead,
    HistoryTrackSearchItemRead,
    HistoryTrackSearchRead,
    HistoryTrackTrajectorySummaryRead,
)
from apps.api.settings import get_settings


@dataclass(frozen=True)
class TrackIdentity:
    result_version_id: int
    camera_id: int
    stream_session_id: int
    track_id: int


def encode_track_key(identity: TrackIdentity) -> str:
    """Encode a stable track identity for the history domain."""

    return f"{identity.result_version_id}:{identity.camera_id}:{identity.stream_session_id}:{identity.track_id}"


def decode_track_key(track_key: str) -> TrackIdentity:
    """Decode the stable history-domain track identity key."""

    tokens = track_key.split(":")
    if len(tokens) != 4:
        raise ValueError("Track key is invalid")
    try:
        result_version_id, camera_id, stream_session_id, track_id = (int(token) for token in tokens)
    except ValueError as error:
        raise ValueError("Track key is invalid") from error
    return TrackIdentity(
        result_version_id=result_version_id,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
        track_id=track_id,
    )


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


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
    job = db.scalar(
        select(AnalysisJob)
        .where(AnalysisJob.target_result_version_id == version.id)
        .order_by(desc(AnalysisJob.created_at), desc(AnalysisJob.id))
    )

    has_queued = False
    has_processing = False
    has_failed = False
    if job is not None and _job_matches_context(
        job,
        camera_ids=camera_ids,
        window_start=window_start,
        window_end=window_end,
    ):
        if job.status == "queued":
            has_queued = True
        elif job.status == "processing":
            has_processing = True
        elif job.status == "failed":
            has_failed = True

    if has_queued or has_processing:
        return "incomplete"
    if has_failed and frame_count > 0:
        return "degraded"
    if frame_count == 0:
        return "no_coverage" if version.is_active else "incomplete"
    if version.is_active:
        return "covered"
    return "incomplete"


def _representative_frame_preview_url(*, track_key: str, frame_index: int) -> str:
    return f"{get_settings().api_prefix}/history/tracks/{track_key}/representative-frames/{frame_index}/preview"


def _resolve_history_handoff_anchor(
    *,
    observed_timestamps: list[datetime],
    preferred_anchor_at: datetime,
) -> tuple[datetime, str]:
    normalized_preferred = _normalize_utc(preferred_anchor_at)
    normalized_observed = [_normalize_utc(timestamp) for timestamp in observed_timestamps]
    if not normalized_observed:
        raise ValueError("Track identity not found")
    if normalized_preferred in normalized_observed:
        return normalized_preferred, "exact"

    nearest_timestamp = min(
        normalized_observed,
        key=lambda timestamp: abs((timestamp - normalized_preferred).total_seconds()),
    )
    return nearest_timestamp, "clamped"


def _anchor_from_row(row: object) -> list[float]:
    if row.anchor_x is not None and row.anchor_y is not None:
        return [float(row.anchor_x), float(row.anchor_y)]
    return [
        float(row.bbox_x1 + row.bbox_x2) / 2.0,
        float(row.bbox_y1 + row.bbox_y2) / 2.0,
    ]


def _representative_row_indexes(row_count: int) -> list[int]:
    if row_count <= 0:
        return []
    indexes = {0, row_count // 2, row_count - 1}
    return sorted(indexes)


def search_history_tracks(
    db: Session,
    *,
    camera_ids: list[int],
    window_start: datetime,
    window_end: datetime,
    result_version_id: int,
    min_duration_seconds: float,
    summary_state: str | None,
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
    if summary_state is not None and summary_state != "tracked":
        return HistoryTrackSearchRead(items=[], total=0, coverage_state="covered")

    rows = db.execute(
        select(
            FrameResult.analysis_result_version_id.label("result_version_id"),
            FrameResult.camera_id.label("camera_id"),
            FrameResult.stream_session_id.label("stream_session_id"),
            TrackObservation.track_id.label("track_id"),
            func.min(FrameResult.absolute_timestamp).label("start_timestamp"),
            func.max(FrameResult.absolute_timestamp).label("end_timestamp"),
            func.count(TrackObservation.id).label("observation_count"),
            func.max(TrackObservation.score).label("max_score"),
        )
        .join(TrackObservation, TrackObservation.frame_result_id == FrameResult.id)
        .where(
            FrameResult.analysis_result_version_id == result_version_id,
            FrameResult.camera_id.in_(resolved_camera_ids),
            FrameResult.absolute_timestamp >= normalized_window_start,
            FrameResult.absolute_timestamp <= normalized_window_end,
        )
        .group_by(
            FrameResult.analysis_result_version_id,
            FrameResult.camera_id,
            FrameResult.stream_session_id,
            TrackObservation.track_id,
        )
        .order_by(
            desc(func.max(FrameResult.absolute_timestamp)),
            asc(FrameResult.camera_id),
            asc(FrameResult.stream_session_id),
            asc(TrackObservation.track_id),
        )
    ).all()

    items: list[HistoryTrackSearchItemRead] = []
    for row in rows:
        start_timestamp = _normalize_utc(row.start_timestamp)
        end_timestamp = _normalize_utc(row.end_timestamp)
        duration_seconds = max((end_timestamp - start_timestamp).total_seconds(), 0.0)
        if duration_seconds < min_duration_seconds:
            continue
        identity = TrackIdentity(
            result_version_id=int(row.result_version_id),
            camera_id=int(row.camera_id),
            stream_session_id=int(row.stream_session_id),
            track_id=int(row.track_id),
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
        items=items[offset : offset + limit],
        total=len(items),
        coverage_state="covered",
    )


def get_history_track_detail(db: Session, *, track_key: str) -> HistoryTrackDetailRead:
    """Load a lightweight track detail view for a stable history-domain track identity."""

    identity = decode_track_key(track_key)
    version = db.get(AnalysisResultVersion, identity.result_version_id)
    if version is None:
        raise ValueError(f"Requested history result version {identity.result_version_id} does not exist")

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
        .where(
            FrameResult.analysis_result_version_id == identity.result_version_id,
            FrameResult.camera_id == identity.camera_id,
            FrameResult.stream_session_id == identity.stream_session_id,
            TrackObservation.track_id == identity.track_id,
        )
        .order_by(asc(FrameResult.absolute_timestamp), asc(FrameResult.id), asc(TrackObservation.id))
    ).all()
    if not rows:
        raise ValueError(f"Track identity '{track_key}' does not exist")

    camera = db.get(Camera, identity.camera_id)
    if camera is None:
        raise ValueError(f"Track identity '{track_key}' references camera {identity.camera_id} that does not exist")

    start_timestamp = _normalize_utc(rows[0].absolute_timestamp)
    end_timestamp = _normalize_utc(rows[-1].absolute_timestamp)
    preferred_anchor_at = start_timestamp + ((end_timestamp - start_timestamp) / 2)
    history_anchor, anchor_state = _resolve_history_handoff_anchor(
        observed_timestamps=[row.absolute_timestamp for row in rows],
        preferred_anchor_at=preferred_anchor_at,
    )
    representative_rows = [rows[index] for index in _representative_row_indexes(len(rows))]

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
            start_anchor=_anchor_from_row(rows[0]),
            end_anchor=_anchor_from_row(rows[-1]),
        ),
        representative_frames=[
            HistoryTrackRepresentativeFrameRead(
                frame_index=index,
                absolute_timestamp=_normalize_utc(row.absolute_timestamp),
                bbox=[
                    float(row.bbox_x1),
                    float(row.bbox_y1),
                    float(row.bbox_x2),
                    float(row.bbox_y2),
                ],
                score=float(row.score),
                alignment_status=str(row.alignment_status),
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
