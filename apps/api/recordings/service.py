from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import build_engine


def _normalize_utc(timestamp: datetime) -> datetime:
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


def _merge_error_messages(*parts: str | None) -> str | None:
    messages: list[str] = []
    for part in parts:
        if part is None:
            continue
        normalized = part.strip()
        if normalized and normalized not in messages:
            messages.append(normalized)
    return "; ".join(messages) if messages else None


def _count_segment_frames(local_path: str) -> int:
    segment_dir = Path(local_path)
    if not segment_dir.exists() or not segment_dir.is_dir():
        return 0
    return sum(1 for frame_path in segment_dir.glob("frame-*.jpg") if frame_path.is_file())


def _apply_reconciled_terminal_state(
    segment: RecordingSegment,
    *,
    end_timestamp: datetime,
    last_error: str | None,
) -> None:
    reconciled_at = _normalize_utc(end_timestamp)
    start_timestamp = _normalize_utc(segment.start_timestamp)
    frame_count = _count_segment_frames(segment.local_path)

    if frame_count > 0:
        status = "partial"
        integrity_flag = "truncated"
    else:
        status = "failed"
        integrity_flag = "missing_file"

    segment.end_timestamp = reconciled_at
    segment.status = status
    segment.integrity_flag = integrity_flag
    segment.frame_count = frame_count
    segment.duration_seconds = max((reconciled_at - start_timestamp).total_seconds(), 0.0)
    segment.fps = frame_count / max(segment.duration_seconds, 1e-6)
    segment.last_error = _merge_error_messages(
        segment.last_error,
        last_error,
        "reconciled stale recording segment",
    )


def create_recording_segment(database_url: str, **kwargs) -> int:
    engine = build_engine(database_url)
    try:
        session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with session_local() as session:
            segment = RecordingSegment(
                end_timestamp=kwargs["start_timestamp"],
                fps=0.0,
                frame_count=0,
                duration_seconds=0.0,
                status="writing",
                integrity_flag="ok",
                **kwargs,
            )
            session.add(segment)
            session.commit()
            session.refresh(segment)
            return segment.id
    finally:
        engine.dispose()


def get_next_recording_segment_index(
    database_url: str,
    *,
    camera_id: int,
    stream_session_id: int,
) -> int:
    engine = build_engine(database_url)
    try:
        session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with session_local() as session:
            last_index = session.scalar(
                select(func.max(RecordingSegment.segment_index)).where(
                    RecordingSegment.camera_id == camera_id,
                    RecordingSegment.stream_session_id == stream_session_id,
                )
            )
            return 0 if last_index is None else int(last_index) + 1
    finally:
        engine.dispose()


def finalize_recording_segment(database_url: str, segment_id: int, **kwargs) -> None:
    engine = build_engine(database_url)
    try:
        session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with session_local() as session:
            segment = session.get(RecordingSegment, segment_id)
            if segment is None:
                return

            start_timestamp = _normalize_utc(segment.start_timestamp)
            end_timestamp = _normalize_utc(kwargs["end_timestamp"])

            segment.end_timestamp = end_timestamp
            segment.status = kwargs["status"]
            segment.integrity_flag = kwargs["integrity_flag"]
            segment.frame_count = kwargs["frame_count"]
            segment.duration_seconds = max(
                (end_timestamp - start_timestamp).total_seconds(),
                0.0,
            )
            segment.fps = segment.frame_count / max(segment.duration_seconds, 1e-6)
            segment.last_error = kwargs.get("last_error")
            session.add(segment)
            session.commit()
    finally:
        engine.dispose()


def reconcile_recording_segment(
    database_url: str,
    segment_id: int,
    *,
    end_timestamp: datetime,
    last_error: str | None,
) -> None:
    engine = build_engine(database_url)
    try:
        session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with session_local() as session:
            segment = session.get(RecordingSegment, segment_id)
            if segment is None:
                return

            _apply_reconciled_terminal_state(
                segment,
                end_timestamp=end_timestamp,
                last_error=last_error,
            )
            session.add(segment)
            session.commit()
    finally:
        engine.dispose()


def reconcile_stale_recording_segments(
    database_url: str,
    *,
    camera_id: int,
    stream_session_id: int,
    end_timestamp: datetime | None = None,
    last_error: str | None = None,
) -> None:
    engine = build_engine(database_url)
    try:
        session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with session_local() as session:
            stale_segments = session.scalars(
                select(RecordingSegment)
                .where(
                    RecordingSegment.camera_id == camera_id,
                    RecordingSegment.stream_session_id == stream_session_id,
                    RecordingSegment.status == "writing",
                )
                .order_by(RecordingSegment.segment_index, RecordingSegment.id)
            ).all()
            if not stale_segments:
                return

            reconciled_at = end_timestamp or datetime.now(UTC)
            for segment in stale_segments:
                _apply_reconciled_terminal_state(
                    segment,
                    end_timestamp=reconciled_at,
                    last_error=last_error,
                )
                session.add(segment)

            session.commit()
    finally:
        engine.dispose()


def mark_recording_segment_failed(
    database_url: str,
    segment_id: int,
    *,
    end_timestamp: datetime,
    frame_count: int,
    last_error: str | None,
) -> None:
    engine = build_engine(database_url)
    try:
        session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with session_local() as session:
            segment = session.get(RecordingSegment, segment_id)
            if segment is None:
                return

            start_timestamp = _normalize_utc(segment.start_timestamp)
            failed_at = _normalize_utc(end_timestamp)

            segment.end_timestamp = failed_at
            segment.status = "failed"
            segment.integrity_flag = "corrupt"
            segment.frame_count = frame_count
            segment.duration_seconds = max(
                (failed_at - start_timestamp).total_seconds(),
                0.0,
            )
            segment.fps = segment.frame_count / max(segment.duration_seconds, 1e-6)
            segment.last_error = last_error
            session.add(segment)
            session.commit()
    finally:
        engine.dispose()
