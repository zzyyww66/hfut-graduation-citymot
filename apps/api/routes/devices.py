from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.bootstrap.camera_thumbnails import ensure_camera_thumbnail
from apps.api.db.models import Camera
from apps.api.devices.schemas import (
    CameraCreate,
    CameraRead,
    CameraUpdate,
    EdgeNodeCreate,
    EdgeNodeRead,
    EdgeNodeUpdate,
    StreamSessionRead,
)
from apps.api.devices.service import (
    DeviceConflictError,
    DeviceNotFoundError,
    create_camera,
    create_edge_node,
    delete_camera,
    delete_edge_node,
    list_cameras,
    list_edge_nodes,
    list_stream_sessions,
    stream_session_to_read,
    stream_sessions_to_read,
    update_camera,
    update_edge_node,
)
from apps.api.devices.session_service import start_stream_session, stop_stream_session

router = APIRouter(prefix="/devices", tags=["devices"])


def _not_found(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


def _conflict(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))


def _service_unavailable(error: TimeoutError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error))


@router.get("/edge-nodes", response_model=list[EdgeNodeRead])
def get_edge_nodes(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[EdgeNodeRead]:
    return [EdgeNodeRead.model_validate(edge_node) for edge_node in list_edge_nodes(db)]


@router.post("/edge-nodes", response_model=EdgeNodeRead, status_code=status.HTTP_201_CREATED)
def post_edge_node(
    payload: EdgeNodeCreate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> EdgeNodeRead:
    try:
        edge_node = create_edge_node(db, payload)
    except DeviceConflictError as error:
        raise _conflict(error) from error
    return EdgeNodeRead.model_validate(edge_node)


@router.patch("/edge-nodes/{edge_node_id}", response_model=EdgeNodeRead)
def patch_edge_node(
    edge_node_id: int,
    payload: EdgeNodeUpdate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> EdgeNodeRead:
    try:
        edge_node = update_edge_node(db, edge_node_id, payload)
    except DeviceNotFoundError as error:
        raise _not_found(error) from error
    except DeviceConflictError as error:
        raise _conflict(error) from error
    return EdgeNodeRead.model_validate(edge_node)


@router.delete("/edge-nodes/{edge_node_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_edge_node(
    edge_node_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> Response:
    try:
        delete_edge_node(db, edge_node_id)
    except DeviceNotFoundError as error:
        raise _not_found(error) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/cameras", response_model=list[CameraRead])
def get_cameras(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[CameraRead]:
    return [CameraRead.model_validate(camera) for camera in list_cameras(db)]


@router.get("/cameras/{camera_id}/thumbnail.jpg")
def get_camera_thumbnail(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> FileResponse:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Camera {camera_id} does not exist",
        )
    thumbnail_path = ensure_camera_thumbnail(camera.slug)
    if thumbnail_path is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Thumbnail for camera {camera.slug} is not available yet",
        )
    return FileResponse(
        str(thumbnail_path),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.post("/cameras", response_model=CameraRead, status_code=status.HTTP_201_CREATED)
def post_camera(
    payload: CameraCreate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> CameraRead:
    try:
        camera = create_camera(db, payload)
    except DeviceNotFoundError as error:
        raise _not_found(error) from error
    except DeviceConflictError as error:
        raise _conflict(error) from error
    return CameraRead.model_validate(camera)


@router.patch("/cameras/{camera_id}", response_model=CameraRead)
def patch_camera(
    camera_id: int,
    payload: CameraUpdate,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> CameraRead:
    try:
        camera = update_camera(db, camera_id, payload)
    except DeviceNotFoundError as error:
        raise _not_found(error) from error
    except DeviceConflictError as error:
        raise _conflict(error) from error
    return CameraRead.model_validate(camera)


@router.delete("/cameras/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_camera(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> Response:
    try:
        delete_camera(db, camera_id)
    except DeviceNotFoundError as error:
        raise _not_found(error) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/stream-sessions", response_model=list[StreamSessionRead])
def get_stream_sessions(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:view")),
) -> list[StreamSessionRead]:
    return stream_sessions_to_read(db, list_stream_sessions(db))


@router.post("/cameras/{camera_id}/start", response_model=StreamSessionRead)
def start_camera(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> StreamSessionRead:
    try:
        stream_session = start_stream_session(db, camera_id)
    except ValueError as error:
        raise _not_found(error) from error
    except TimeoutError as error:
        raise _service_unavailable(error) from error
    return stream_session_to_read(db, stream_session)


@router.post("/cameras/{camera_id}/stop", response_model=StreamSessionRead)
def stop_camera(
    camera_id: int,
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("devices:manage")),
) -> StreamSessionRead:
    try:
        stream_session = stop_stream_session(db, camera_id)
    except ValueError as error:
        raise _not_found(error) from error
    return stream_session_to_read(db, stream_session)
