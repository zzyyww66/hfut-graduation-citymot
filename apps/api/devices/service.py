from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models.devices import Camera, EdgeNode, StreamSession
from apps.api.devices.schemas import CameraCreate, CameraUpdate, EdgeNodeCreate, EdgeNodeUpdate


def list_edge_nodes(db: Session) -> list[EdgeNode]:
    return list(db.scalars(select(EdgeNode).order_by(EdgeNode.name.asc(), EdgeNode.id.asc())))


def create_edge_node(db: Session, payload: EdgeNodeCreate) -> EdgeNode:
    edge_node = EdgeNode(**payload.model_dump())
    db.add(edge_node)
    db.commit()
    db.refresh(edge_node)
    return edge_node


def update_edge_node(db: Session, edge_node_id: int, payload: EdgeNodeUpdate) -> EdgeNode:
    edge_node = db.scalar(select(EdgeNode).where(EdgeNode.id == edge_node_id))
    if edge_node is None:
        raise ValueError(f"Edge node {edge_node_id} does not exist")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(edge_node, field, value)

    db.add(edge_node)
    db.commit()
    db.refresh(edge_node)
    return edge_node


def delete_edge_node(db: Session, edge_node_id: int) -> None:
    edge_node = db.scalar(select(EdgeNode).where(EdgeNode.id == edge_node_id))
    if edge_node is None:
        raise ValueError(f"Edge node {edge_node_id} does not exist")

    db.delete(edge_node)
    db.commit()


def list_cameras(db: Session) -> list[Camera]:
    return list(db.scalars(select(Camera).order_by(Camera.name.asc(), Camera.id.asc())))


def create_camera(db: Session, payload: CameraCreate) -> Camera:
    camera = Camera(**payload.model_dump())
    db.add(camera)
    db.commit()
    db.refresh(camera)
    return camera


def update_camera(db: Session, camera_id: int, payload: CameraUpdate) -> Camera:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(camera, field, value)

    db.add(camera)
    db.commit()
    db.refresh(camera)
    return camera


def delete_camera(db: Session, camera_id: int) -> None:
    camera = db.scalar(select(Camera).where(Camera.id == camera_id))
    if camera is None:
        raise ValueError(f"Camera {camera_id} does not exist")

    db.delete(camera)
    db.commit()


def list_stream_sessions(db: Session) -> list[StreamSession]:
    statement = select(StreamSession).order_by(StreamSession.started_at.desc(), StreamSession.id.desc())
    return list(db.scalars(statement))
