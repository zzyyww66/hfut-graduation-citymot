from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, StreamSession
from apps.api.devices import SESSION_STATUSES
from apps.api.devices.adapters import get_source_adapter, normalize_camera_source
from apps.api.devices.runtime import RuntimeSessionDescriptor, get_ingestion_runtime_manager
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


def _database_url_for_session(db: Session) -> str:
    bind = db.get_bind()
    if bind is None:
        raise ValueError("Database bind is not configured")
    return bind.url.render_as_string(hide_password=False)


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
    runtime_manager = get_ingestion_runtime_manager()
    settings = get_settings()
    camera = db.scalar(_select_camera_for_mutation(camera_id, db))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    existing_stream_session = _collapse_active_stream_sessions(db, camera, keep_active=True)
    if existing_stream_session is not None:
        if not runtime_manager.has_active_session(camera.id):
            normalized_source = normalize_camera_source(camera)
            runtime_manager.start_session(
                RuntimeSessionDescriptor(
                    camera_id=camera.id,
                    camera_slug=camera.slug,
                    stream_session_id=existing_stream_session.id,
                    stream_session_started_at=existing_stream_session.started_at,
                    normalized_source=normalized_source,
                    adapter=get_source_adapter(camera.source_type),
                    reconnect_backoff_seconds=existing_stream_session.reconnect_backoff_seconds,
                    health_poll_interval_seconds=settings.stream_health_poll_interval_seconds,
                    recordings_root=str(settings.recordings_root),
                    recording_segment_duration_seconds=settings.recording_segment_duration_seconds,
                    recording_retention_days=settings.recording_retention_days,
                    result_manifest_path=str(settings.result_manifest_path),
                    result_replay_batch_size=settings.result_replay_batch_size,
                    result_replay_tick_seconds=settings.result_replay_tick_seconds,
                    edge_ingest_api_base_url=settings.edge_ingest_api_base_url,
                    edge_ingest_token=settings.edge_ingest_token.get_secret_value(),
                    database_url=_database_url_for_session(db),
                )
            )
            db.refresh(existing_stream_session)
        db.commit()
        db.refresh(existing_stream_session)
        return existing_stream_session

    source_adapter = get_source_adapter(camera.source_type)
    normalized_source = normalize_camera_source(camera)
    status = "starting"
    if status not in SESSION_STATUSES:
        raise ValueError(f"Unsupported stream session status: {status}")

    stream_session = StreamSession(
        camera_id=camera.id,
        status=status,
        health_state="initializing",
        reconnect_attempts=0,
        reconnect_backoff_seconds=get_settings().stream_reconnect_backoff_seconds,
        normalized_source=normalized_source.to_json(),
        last_error=None,
        started_at=datetime.now(UTC),
    )
    camera.status = status
    camera.last_error = None
    db.add(stream_session)
    db.add(camera)
    db.commit()
    db.refresh(stream_session)
    runtime_manager.start_session(
        RuntimeSessionDescriptor(
            camera_id=camera.id,
            camera_slug=camera.slug,
            stream_session_id=stream_session.id,
            stream_session_started_at=stream_session.started_at,
            normalized_source=normalized_source,
            adapter=source_adapter,
            reconnect_backoff_seconds=stream_session.reconnect_backoff_seconds,
            health_poll_interval_seconds=settings.stream_health_poll_interval_seconds,
            recordings_root=str(settings.recordings_root),
            recording_segment_duration_seconds=settings.recording_segment_duration_seconds,
            recording_retention_days=settings.recording_retention_days,
            result_manifest_path=str(settings.result_manifest_path),
            result_replay_batch_size=settings.result_replay_batch_size,
            result_replay_tick_seconds=settings.result_replay_tick_seconds,
            edge_ingest_api_base_url=settings.edge_ingest_api_base_url,
            edge_ingest_token=settings.edge_ingest_token.get_secret_value(),
            database_url=_database_url_for_session(db),
        )
    )
    db.refresh(stream_session)
    return stream_session


def stop_stream_session(db: Session, camera_id: int) -> StreamSession:
    runtime_manager = get_ingestion_runtime_manager()
    camera = db.scalar(_select_camera_for_mutation(camera_id, db))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    stream_session = db.scalars(_select_active_stream_sessions(camera_id, db)).first()
    if stream_session is None:
        raise ValueError(f"Camera {camera_id} has no active stream session")

    runtime_manager.stop_session(camera.id)
    _collapse_active_stream_sessions(db, camera, keep_active=False)
    db.commit()
    db.refresh(stream_session)
    camera.status = "stopped"
    camera.last_error = stream_session.last_error
    db.add(camera)
    db.commit()
    db.refresh(stream_session)
    return stream_session
