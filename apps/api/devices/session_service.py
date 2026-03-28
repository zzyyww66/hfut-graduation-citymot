from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, StreamSession
from apps.api.devices import SESSION_STATUSES
from apps.api.devices.adapters import normalize_camera_source
from apps.api.settings import get_settings


def start_stream_session(db: Session, camera_id: int) -> StreamSession:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    existing_stream_session = db.scalars(
        select(StreamSession)
        .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
        .order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    ).first()
    if existing_stream_session is not None:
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
    stream_session = db.scalars(
        select(StreamSession)
        .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
        .order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    ).first()
    if stream_session is None:
        raise ValueError(f"Camera {camera_id} has no active stream session")

    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    stream_session.status = "stopped"
    stream_session.stopped_at = datetime.now(UTC)
    camera.status = "stopped"
    db.add(stream_session)
    db.add(camera)
    db.commit()
    db.refresh(stream_session)
    return stream_session
