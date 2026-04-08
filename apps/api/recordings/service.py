from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, sessionmaker

from apps.api.db.models.devices import Camera
from apps.api.db.models.recordings import RecordingSegment
from apps.api.db.session import build_engine
from apps.api.settings import get_settings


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


def touch_recording_segment(
    database_url: str,
    segment_id: int,
    *,
    end_timestamp: datetime,
    frame_count: int,
) -> None:
    engine = build_engine(database_url)
    try:
        session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        with session_local() as session:
            segment = session.get(RecordingSegment, segment_id)
            if segment is None or segment.status != "writing":
                return

            start_timestamp = _normalize_utc(segment.start_timestamp)
            touched_at = _normalize_utc(end_timestamp)
            segment.end_timestamp = touched_at
            segment.frame_count = frame_count
            segment.duration_seconds = max((touched_at - start_timestamp).total_seconds(), 0.0)
            segment.fps = segment.frame_count / max(segment.duration_seconds, 1e-6)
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


def list_recording_segments(
    db: Session,
    *,
    camera_id: int,
    start: datetime,
    end: datetime,
    include_expired: bool = False,
) -> list[RecordingSegment]:
    normalized_start = _normalize_utc(start)
    normalized_end = _normalize_utc(end)

    statement = (
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.start_timestamp < normalized_end,
            RecordingSegment.end_timestamp > normalized_start,
        )
        .order_by(
            RecordingSegment.start_timestamp.asc(),
            RecordingSegment.segment_index.asc(),
            RecordingSegment.id.asc(),
        )
    )
    if not include_expired:
        statement = statement.where(RecordingSegment.status != "expired")

    return list(db.scalars(statement).all())


def ensure_camera_exists(db: Session, camera_id: int) -> None:
    camera_exists = db.scalar(
        select(Camera.id)
        .where(Camera.id == camera_id)
        .limit(1)
    )
    if camera_exists is None:
        raise ValueError(f"Camera {camera_id} does not exist")


def build_recording_gaps(
    *,
    start: datetime,
    end: datetime,
    segments: list[RecordingSegment],
) -> list[dict[str, datetime | str]]:
    normalized_start = _normalize_utc(start)
    normalized_end = _normalize_utc(end)
    cursor = normalized_start
    gaps: list[dict[str, datetime | str]] = []

    for segment in segments:
        segment_start = _normalize_utc(segment.start_timestamp)
        segment_end = _normalize_utc(segment.end_timestamp)

        if segment_start > cursor:
            gaps.append(
                {
                    "start_timestamp": cursor,
                    "end_timestamp": segment_start,
                    "reason": "missing_coverage",
                }
            )

        if segment.status in {"partial", "failed"} or segment.integrity_flag != "ok":
            degraded_start = max(segment_start, normalized_start)
            degraded_end = min(segment_end, normalized_end)
            if degraded_start < degraded_end:
                gaps.append(
                    {
                        "start_timestamp": degraded_start,
                        "end_timestamp": degraded_end,
                        "reason": "degraded_segment",
                    }
                )

        cursor = max(cursor, min(segment_end, normalized_end))
        if cursor >= normalized_end:
            break

    if cursor < normalized_end:
        gaps.append(
            {
                "start_timestamp": cursor,
                "end_timestamp": normalized_end,
                "reason": "missing_coverage",
            }
        )

    return gaps


def _get_runtime_snapshot(camera_id: int):
    # Imported lazily to avoid the runtime -> recorder -> service import cycle.
    from apps.api.devices.runtime import get_ingestion_runtime_manager

    return get_ingestion_runtime_manager().get_recording_snapshot(camera_id)


def get_camera_recording_status(
    db: Session,
    camera_id: int,
    *,
    include_expired: bool = True,
) -> dict[str, object]:
    ensure_camera_exists(db, camera_id)
    runtime_snapshot = _get_runtime_snapshot(camera_id)
    latest_segment_statement = (
        select(RecordingSegment)
        .where(RecordingSegment.camera_id == camera_id)
        .order_by(RecordingSegment.end_timestamp.desc(), RecordingSegment.id.desc())
    )
    if not include_expired:
        latest_segment_statement = latest_segment_statement.where(RecordingSegment.status != "expired")

    latest_segment = db.scalars(latest_segment_statement).first()

    if latest_segment is None:
        writer_active = False if runtime_snapshot is None else runtime_snapshot.writer_active
        return {
            "camera_id": camera_id,
            "health_state": "recording" if writer_active else "idle",
            "writer_active": writer_active,
            "active_segment_id": None if runtime_snapshot is None else runtime_snapshot.active_segment_id,
            "latest_error": None if runtime_snapshot is None else runtime_snapshot.last_recorder_error,
            "last_finalized_at": None if runtime_snapshot is None else runtime_snapshot.latest_finalized_at,
            "retention_days": get_settings().recording_retention_days,
            "next_expiry_at": None,
        }

    latest_finalize_at = (
        runtime_snapshot.latest_finalized_at
        if runtime_snapshot is not None and runtime_snapshot.latest_finalized_at is not None
        else _normalize_utc(latest_segment.end_timestamp)
    )
    latest_error = latest_segment.last_error
    if runtime_snapshot is not None and runtime_snapshot.last_recorder_error is not None:
        latest_error = runtime_snapshot.last_recorder_error

    health_state = "recording"
    stale_cutoff_timestamp = datetime.now(UTC).timestamp() - get_settings().recording_health_stale_seconds
    if (
        latest_segment.status in {"failed", "partial"}
        or latest_segment.integrity_flag != "ok"
        or latest_error is not None
    ):
        health_state = "degraded"
    elif runtime_snapshot is not None and runtime_snapshot.writer_active:
        health_state = "recording"
    elif latest_finalize_at.timestamp() < stale_cutoff_timestamp:
        health_state = "stale"

    next_expiry_segment = db.scalars(
        select(RecordingSegment)
        .where(
            RecordingSegment.camera_id == camera_id,
            RecordingSegment.retention_expires_at.is_not(None),
            RecordingSegment.status != "expired",
        )
        .order_by(RecordingSegment.retention_expires_at.asc(), RecordingSegment.id.asc())
    ).first()

    return {
        "camera_id": camera_id,
        "health_state": health_state,
        "writer_active": False if runtime_snapshot is None else runtime_snapshot.writer_active,
        "active_segment_id": None if runtime_snapshot is None else runtime_snapshot.active_segment_id,
        "latest_segment_id": latest_segment.id,
        "latest_segment_status": latest_segment.status,
        "latest_integrity_flag": latest_segment.integrity_flag,
        "latest_error": latest_error,
        "last_finalized_at": latest_finalize_at,
        "retention_days": get_settings().recording_retention_days,
        "next_expiry_at": (
            None
            if next_expiry_segment is None or next_expiry_segment.retention_expires_at is None
            else _normalize_utc(next_expiry_segment.retention_expires_at)
        ),
    }


def list_camera_recording_statuses(
    db: Session,
    camera_ids: list[int],
    *,
    include_expired: bool = True,
) -> dict[int, dict[str, object]]:
    if not camera_ids:
        return {}

    unique_camera_ids = list(dict.fromkeys(camera_ids))
    runtime_snapshots = {
        camera_id: _get_runtime_snapshot(camera_id)
        for camera_id in unique_camera_ids
    }

    latest_segment_candidates = (
        select(
            RecordingSegment.id.label("segment_id"),
            RecordingSegment.camera_id.label("camera_id"),
            func.row_number()
            .over(
                partition_by=RecordingSegment.camera_id,
                order_by=(desc(RecordingSegment.end_timestamp), desc(RecordingSegment.id)),
            )
            .label("segment_rank"),
        )
        .where(RecordingSegment.camera_id.in_(unique_camera_ids))
    )
    if not include_expired:
        latest_segment_candidates = latest_segment_candidates.where(RecordingSegment.status != "expired")

    latest_segment_candidates = latest_segment_candidates.subquery()
    latest_segments = {
        int(segment.camera_id): segment
        for segment in db.scalars(
            select(RecordingSegment)
            .join(
                latest_segment_candidates,
                RecordingSegment.id == latest_segment_candidates.c.segment_id,
            )
            .where(latest_segment_candidates.c.segment_rank == 1)
            .order_by(RecordingSegment.camera_id.asc(), RecordingSegment.id.asc())
        )
    }

    next_expiry_candidates = (
        select(
            RecordingSegment.id.label("segment_id"),
            RecordingSegment.camera_id.label("camera_id"),
            func.row_number()
            .over(
                partition_by=RecordingSegment.camera_id,
                order_by=(RecordingSegment.retention_expires_at.asc(), RecordingSegment.id.asc()),
            )
            .label("segment_rank"),
        )
        .where(
            RecordingSegment.camera_id.in_(unique_camera_ids),
            RecordingSegment.retention_expires_at.is_not(None),
            RecordingSegment.status != "expired",
        )
    )
    next_expiry_candidates = next_expiry_candidates.subquery()
    next_expiry_segments = {
        int(segment.camera_id): segment
        for segment in db.scalars(
            select(RecordingSegment)
            .join(
                next_expiry_candidates,
                RecordingSegment.id == next_expiry_candidates.c.segment_id,
            )
            .where(next_expiry_candidates.c.segment_rank == 1)
            .order_by(RecordingSegment.camera_id.asc(), RecordingSegment.id.asc())
        )
    }

    stale_cutoff_timestamp = datetime.now(UTC).timestamp() - get_settings().recording_health_stale_seconds
    retention_days = get_settings().recording_retention_days
    statuses: dict[int, dict[str, object]] = {}
    for camera_id in unique_camera_ids:
        runtime_snapshot = runtime_snapshots.get(camera_id)
        latest_segment = latest_segments.get(camera_id)
        if latest_segment is None:
            writer_active = False if runtime_snapshot is None else runtime_snapshot.writer_active
            statuses[camera_id] = {
                "camera_id": camera_id,
                "health_state": "recording" if writer_active else "idle",
                "writer_active": writer_active,
                "active_segment_id": None if runtime_snapshot is None else runtime_snapshot.active_segment_id,
                "latest_error": None if runtime_snapshot is None else runtime_snapshot.last_recorder_error,
                "last_finalized_at": None if runtime_snapshot is None else runtime_snapshot.latest_finalized_at,
                "retention_days": retention_days,
                "next_expiry_at": None,
            }
            continue

        latest_finalize_at = (
            runtime_snapshot.latest_finalized_at
            if runtime_snapshot is not None and runtime_snapshot.latest_finalized_at is not None
            else _normalize_utc(latest_segment.end_timestamp)
        )
        latest_error = latest_segment.last_error
        if runtime_snapshot is not None and runtime_snapshot.last_recorder_error is not None:
            latest_error = runtime_snapshot.last_recorder_error

        health_state = "recording"
        if (
            latest_segment.status in {"failed", "partial"}
            or latest_segment.integrity_flag != "ok"
            or latest_error is not None
        ):
            health_state = "degraded"
        elif runtime_snapshot is not None and runtime_snapshot.writer_active:
            health_state = "recording"
        elif latest_finalize_at.timestamp() < stale_cutoff_timestamp:
            health_state = "stale"

        next_expiry_segment = next_expiry_segments.get(camera_id)
        statuses[camera_id] = {
            "camera_id": camera_id,
            "health_state": health_state,
            "writer_active": False if runtime_snapshot is None else runtime_snapshot.writer_active,
            "active_segment_id": None if runtime_snapshot is None else runtime_snapshot.active_segment_id,
            "latest_segment_id": latest_segment.id,
            "latest_segment_status": latest_segment.status,
            "latest_integrity_flag": latest_segment.integrity_flag,
            "latest_error": latest_error,
            "last_finalized_at": latest_finalize_at,
            "retention_days": retention_days,
            "next_expiry_at": (
                None
                if next_expiry_segment is None or next_expiry_segment.retention_expires_at is None
                else _normalize_utc(next_expiry_segment.retention_expires_at)
            ),
        }

    return statuses
