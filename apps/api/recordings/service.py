from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import build_engine


def _normalize_utc(timestamp: datetime) -> datetime:
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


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
