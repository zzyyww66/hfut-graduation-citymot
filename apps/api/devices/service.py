from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.analysis.binding_service import resolve_stream_analysis_binding
from apps.api.db.models import FrameResult, RecordingSegment, TrackEvent, TrackObservation
from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.devices.schemas import CameraCreate, CameraUpdate, EdgeNodeCreate, EdgeNodeUpdate, StreamSessionRead

CAMERA_SOURCE_FIELDS = frozenset({"edge_node_id", "source_type", "source_uri"})
DEMO_HIDDEN_CAMERA_CONFIG_KEY = "demo_hidden_camera"


class DeviceNotFoundError(ValueError):
    """Raised when a referenced device resource does not exist."""


class DeviceConflictError(ValueError):
    """Raised when a write would violate a unique device constraint."""


def _get_edge_node(db: Session, edge_node_id: int) -> EdgeNode | None:
    return db.scalar(select(EdgeNode).where(EdgeNode.id == edge_node_id))


def _ensure_edge_node_exists(db: Session, edge_node_id: int | None) -> None:
    if edge_node_id is None:
        return
    if _get_edge_node(db, edge_node_id) is None:
        raise DeviceNotFoundError(f"Edge node {edge_node_id} does not exist")


def _raise_edge_node_conflict_if_needed(
    db: Session,
    *,
    slug: str | None = None,
    name: str | None = None,
    exclude_id: int | None = None,
) -> None:
    if slug is not None:
        statement = select(EdgeNode).where(EdgeNode.slug == slug)
        existing = db.scalar(statement)
        if existing is not None and existing.id != exclude_id:
            raise DeviceConflictError(f"Edge node slug '{slug}' already exists")

    if name is not None:
        statement = select(EdgeNode).where(EdgeNode.name == name)
        existing = db.scalar(statement)
        if existing is not None and existing.id != exclude_id:
            raise DeviceConflictError(f"Edge node name '{name}' already exists")


def _raise_camera_conflict_if_needed(
    db: Session,
    *,
    slug: str | None = None,
    exclude_id: int | None = None,
) -> None:
    if slug is None:
        return

    statement = select(Camera).where(Camera.slug == slug)
    existing = db.scalar(statement)
    if existing is not None and existing.id != exclude_id:
        raise DeviceConflictError(f"Camera slug '{slug}' already exists")


def _commit_or_raise_conflict(db: Session, detail: str) -> None:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise DeviceConflictError(detail) from error


def _camera_has_active_stream_session(db: Session, camera_id: int) -> bool:
    statement = (
        select(StreamSession.id)
        .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
        .limit(1)
    )
    return db.scalar(statement) is not None


def list_edge_nodes(db: Session) -> list[EdgeNode]:
    return list(db.scalars(select(EdgeNode).order_by(EdgeNode.name.asc(), EdgeNode.id.asc())))


def create_edge_node(db: Session, payload: EdgeNodeCreate) -> EdgeNode:
    _raise_edge_node_conflict_if_needed(db, slug=payload.slug, name=payload.name)
    edge_node = EdgeNode(**payload.model_dump())
    db.add(edge_node)
    _commit_or_raise_conflict(db, "Edge node already exists")
    db.refresh(edge_node)
    return edge_node


def update_edge_node(db: Session, edge_node_id: int, payload: EdgeNodeUpdate) -> EdgeNode:
    edge_node = db.scalar(select(EdgeNode).where(EdgeNode.id == edge_node_id))
    if edge_node is None:
        raise DeviceNotFoundError(f"Edge node {edge_node_id} does not exist")

    updated_values = payload.model_dump(exclude_unset=True)
    _raise_edge_node_conflict_if_needed(
        db,
        slug=updated_values.get("slug"),
        name=updated_values.get("name"),
        exclude_id=edge_node.id,
    )

    for field, value in updated_values.items():
        setattr(edge_node, field, value)

    db.add(edge_node)
    _commit_or_raise_conflict(db, f"Edge node {edge_node_id} conflicts with an existing edge node")
    db.refresh(edge_node)
    return edge_node


def delete_edge_node(db: Session, edge_node_id: int) -> None:
    edge_node = db.scalar(select(EdgeNode).where(EdgeNode.id == edge_node_id))
    if edge_node is None:
        raise DeviceNotFoundError(f"Edge node {edge_node_id} does not exist")

    db.delete(edge_node)
    db.commit()


def is_demo_hidden_camera(camera: Camera) -> bool:
    config = camera.config
    return isinstance(config, dict) and isinstance(config.get(DEMO_HIDDEN_CAMERA_CONFIG_KEY), dict)


def _demo_hidden_config(camera: Camera) -> dict[str, object] | None:
    config = camera.config
    if not isinstance(config, dict):
        return None
    hidden_config = config.get(DEMO_HIDDEN_CAMERA_CONFIG_KEY)
    return hidden_config if isinstance(hidden_config, dict) else None


def _camera_config_without_demo_hidden_marker(camera: Camera) -> dict[str, object] | None:
    config = dict(camera.config or {})
    config.pop(DEMO_HIDDEN_CAMERA_CONFIG_KEY, None)
    return config or None


def _demo_restore_source_slug(payload: CameraCreate) -> str | None:
    if payload.source_type != "simulated_edge":
        return None
    source_slug = payload.source_uri.strip().strip("/")
    if not source_slug or "/" in source_slug or "\\" in source_slug:
        return None
    return source_slug


def _hidden_camera_sort_key(db: Session, camera: Camera) -> tuple[int, str, int]:
    hidden_config = _demo_hidden_config(camera) or {}
    return (
        _camera_restore_payload_score(db, camera),
        str(hidden_config.get("hidden_at") or ""),
        int(camera.id or 0),
    )


def _camera_restore_payload_score(db: Session, camera: Camera) -> int:
    stream_session_count = int(
        db.scalar(select(func.count(StreamSession.id)).where(StreamSession.camera_id == camera.id)) or 0
    )
    frame_count = int(
        db.scalar(select(func.count(FrameResult.id)).where(FrameResult.camera_id == camera.id)) or 0
    )
    track_count = int(
        db.scalar(
            select(func.count(TrackObservation.frame_result_id))
            .join(FrameResult, TrackObservation.frame_result_id == FrameResult.id)
            .where(FrameResult.camera_id == camera.id)
        )
        or 0
    )
    event_count = int(
        db.scalar(select(func.count(TrackEvent.id)).where(TrackEvent.camera_id == camera.id)) or 0
    )
    recording_count = int(
        db.scalar(select(func.count(RecordingSegment.id)).where(RecordingSegment.camera_id == camera.id)) or 0
    )
    return (
        recording_count * 1_000_000_000
        + event_count * 1_000_000
        + track_count * 1_000
        + frame_count
        + stream_session_count
    )


def _find_hidden_demo_camera_for_create(db: Session, payload: CameraCreate) -> Camera | None:
    source_slug = _demo_restore_source_slug(payload)
    if source_slug is None:
        return None

    cameras = list(db.scalars(select(Camera)))
    candidates: list[Camera] = []
    for camera in cameras:
        hidden_config = _demo_hidden_config(camera)
        if hidden_config is None:
            continue
        original_slug = hidden_config.get("original_slug")
        if original_slug == source_slug or camera.source_uri == source_slug:
            candidates.append(camera)

    if not candidates:
        return None
    return sorted(candidates, key=lambda camera: _hidden_camera_sort_key(db, camera), reverse=True)[0]


def _restore_hidden_demo_camera_for_create(
    db: Session,
    *,
    camera: Camera,
    payload: CameraCreate,
) -> Camera:
    camera.slug = payload.slug
    camera.name = payload.name
    camera.edge_node_id = payload.edge_node_id
    camera.source_type = payload.source_type
    camera.source_uri = payload.source_uri
    camera.status = "idle"
    camera.last_error = None
    camera.config = _camera_config_without_demo_hidden_marker(camera)
    db.add(camera)
    _commit_or_raise_conflict(db, "Camera already exists")
    db.refresh(camera)
    return camera


def list_cameras(db: Session, *, include_demo_hidden: bool = False) -> list[Camera]:
    cameras = list(db.scalars(select(Camera).order_by(Camera.name.asc(), Camera.id.asc())))
    if include_demo_hidden:
        return cameras
    return [camera for camera in cameras if not is_demo_hidden_camera(camera)]


def create_camera(db: Session, payload: CameraCreate) -> Camera:
    _ensure_edge_node_exists(db, payload.edge_node_id)
    _raise_camera_conflict_if_needed(db, slug=payload.slug)
    hidden_demo_camera = _find_hidden_demo_camera_for_create(db, payload)
    if hidden_demo_camera is not None:
        return _restore_hidden_demo_camera_for_create(
            db,
            camera=hidden_demo_camera,
            payload=payload,
        )
    camera = Camera(**payload.model_dump())
    db.add(camera)
    _commit_or_raise_conflict(db, "Camera already exists")
    db.refresh(camera)
    return camera


def update_camera(db: Session, camera_id: int, payload: CameraUpdate) -> Camera:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise DeviceNotFoundError(f"Camera {camera_id} does not exist")

    updated_values = payload.model_dump(exclude_unset=True)
    if CAMERA_SOURCE_FIELDS.intersection(updated_values) and _camera_has_active_stream_session(
        db, camera.id
    ):
        raise DeviceConflictError(
            f"Camera {camera_id} has an active stream session; stop it before changing source settings"
        )
    if "edge_node_id" in updated_values:
        _ensure_edge_node_exists(db, updated_values["edge_node_id"])
    _raise_camera_conflict_if_needed(
        db,
        slug=updated_values.get("slug"),
        exclude_id=camera.id,
    )

    for field, value in updated_values.items():
        setattr(camera, field, value)

    db.add(camera)
    _commit_or_raise_conflict(db, f"Camera {camera_id} conflicts with an existing camera")
    db.refresh(camera)
    return camera


def delete_camera(db: Session, camera_id: int) -> None:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise DeviceNotFoundError(f"Camera {camera_id} does not exist")

    db.delete(camera)
    db.commit()


def list_stream_sessions(db: Session) -> list[StreamSession]:
    statement = select(StreamSession).order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    return list(db.scalars(statement))


def list_active_stream_sessions(
    db: Session,
    *,
    camera_ids: list[int] | None = None,
) -> list[StreamSession]:
    statement = select(StreamSession).where(StreamSession.stopped_at.is_(None))
    if camera_ids is not None:
        statement = statement.where(StreamSession.camera_id.in_(camera_ids))
    statement = statement.order_by(
        StreamSession.camera_id.asc(),
        desc(StreamSession.started_at),
        desc(StreamSession.id),
    )
    return list(db.scalars(statement))


def stream_session_to_read(db: Session, stream_session: StreamSession) -> StreamSessionRead:
    analysis_binding = resolve_stream_analysis_binding(db, stream_session=stream_session)
    return StreamSessionRead.model_validate(
        {
            "id": stream_session.id,
            "camera_id": stream_session.camera_id,
            "status": stream_session.status,
            "health_state": stream_session.health_state,
            "reconnect_attempts": stream_session.reconnect_attempts,
            "reconnect_backoff_seconds": stream_session.reconnect_backoff_seconds,
            "normalized_source": stream_session.normalized_source,
            "last_error": stream_session.last_error,
            "analysis_state": analysis_binding.analysis_state,
            "analysis_origin": analysis_binding.analysis_origin,
            "active_result_version_id": analysis_binding.active_result_version_id,
            "active_analysis_job_id": analysis_binding.active_analysis_job_id,
            "analysis_failure_stage": analysis_binding.analysis_failure_stage,
            "analysis_failure_reason": analysis_binding.analysis_failure_reason,
            "started_at": stream_session.started_at,
            "last_heartbeat_at": stream_session.last_heartbeat_at,
            "stopped_at": stream_session.stopped_at,
        }
    )


def stream_sessions_to_read(db: Session, stream_sessions: list[StreamSession]) -> list[StreamSessionRead]:
    from apps.api.analysis.binding_service import resolve_stream_analysis_bindings

    bindings = resolve_stream_analysis_bindings(db, stream_sessions=stream_sessions)
    result: list[StreamSessionRead] = []
    for stream_session in stream_sessions:
        analysis_binding = bindings.get(int(stream_session.id))
        if analysis_binding is None:
            analysis_binding = resolve_stream_analysis_binding(db, stream_session=stream_session)
        result.append(
            StreamSessionRead.model_validate(
                {
                    "id": stream_session.id,
                    "camera_id": stream_session.camera_id,
                    "status": stream_session.status,
                    "health_state": stream_session.health_state,
                    "reconnect_attempts": stream_session.reconnect_attempts,
                    "reconnect_backoff_seconds": stream_session.reconnect_backoff_seconds,
                    "normalized_source": stream_session.normalized_source,
                    "last_error": stream_session.last_error,
                    "analysis_state": analysis_binding.analysis_state,
                    "analysis_origin": analysis_binding.analysis_origin,
                    "active_result_version_id": analysis_binding.active_result_version_id,
                    "active_analysis_job_id": analysis_binding.active_analysis_job_id,
                    "analysis_failure_stage": analysis_binding.analysis_failure_stage,
                    "analysis_failure_reason": analysis_binding.analysis_failure_reason,
                    "started_at": stream_session.started_at,
                    "last_heartbeat_at": stream_session.last_heartbeat_at,
                    "stopped_at": stream_session.stopped_at,
                }
            )
        )
    return result
