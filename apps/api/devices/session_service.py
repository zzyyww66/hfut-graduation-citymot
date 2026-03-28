from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, StreamSession
from apps.api.devices import SESSION_STATUSES
from apps.api.devices.adapters import normalize_camera_source
from apps.api.settings import get_settings


def _supports_row_locking(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name not in {"sqlite"}


def _select_active_stream_sessions(camera_id: int, db: Session):
    statement = (
        select(StreamSession)
        .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
        .order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    )
    if _supports_row_locking(db):
        statement = statement.with_for_update()
    return statement


def _select_camera_for_mutation(camera_id: int, db: Session):
    statement = select(Camera).where(Camera.id == camera_id)
    if _supports_row_locking(db):
        statement = statement.with_for_update()
    return statement


def _collapse_active_stream_sessions(
    db: Session,
    camera: Camera,
    *,
    keep_active: bool,
) -> StreamSession | None:
    active_stream_sessions = db.scalars(_select_active_stream_sessions(camera.id, db)).all()
    if not active_stream_sessions:
        return None

    survivor = active_stream_sessions[0] if keep_active else None
    stopped_at = datetime.now(UTC)
    duplicate_sessions = active_stream_sessions[1:] if keep_active else active_stream_sessions

    for duplicate_session in duplicate_sessions:
        duplicate_session.status = "stopped"
        duplicate_session.stopped_at = stopped_at
        db.add(duplicate_session)

    if survivor is not None:
        camera.status = survivor.status
        camera.last_error = survivor.last_error
        db.add(camera)

    return survivor


def start_stream_session(db: Session, camera_id: int) -> StreamSession:
    camera = db.scalar(_select_camera_for_mutation(camera_id, db))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    existing_stream_session = _collapse_active_stream_sessions(db, camera, keep_active=True)
    if existing_stream_session is not None:
        db.commit()
        db.refresh(existing_stream_session)
        return existing_stream_session

    normalized_source = normalize_camera_source(camera)
    status = "running" if normalized_source.health_state == "healthy" else "degraded"
    if status not in SESSION_STATUSES:
        raise ValueError(f"Unsupported stream session status: {status}")

    stream_session = StreamSession(
        camera_id=camera.id,
        status=status,
        health_state=normalized_source.health_state,
        reconnect_attempts=0 if status == "running" else 1,
        reconnect_backoff_seconds=get_settings().stream_reconnect_backoff_seconds,
        normalized_source=normalized_source.to_json(),
        last_error=normalized_source.last_error,
    )
    camera.status = status
    camera.last_error = normalized_source.last_error
    db.add(stream_session)
    db.add(camera)
    db.commit()
    db.refresh(stream_session)
    return stream_session


def stop_stream_session(db: Session, camera_id: int) -> StreamSession:
    camera = db.scalar(_select_camera_for_mutation(camera_id, db))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    stream_session = db.scalars(_select_active_stream_sessions(camera_id, db)).first()
    if stream_session is None:
        raise ValueError(f"Camera {camera_id} has no active stream session")

    _collapse_active_stream_sessions(db, camera, keep_active=False)
    camera.status = "stopped"
    db.add(camera)
    db.commit()
    db.refresh(stream_session)
    return stream_session
