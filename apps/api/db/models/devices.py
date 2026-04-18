from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, Table, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apps.api.db.base import Base

camera_group_members = Table(
    "camera_group_members",
    Base.metadata,
    Column("camera_group_id", ForeignKey("camera_groups.id", ondelete="CASCADE"), primary_key=True),
    Column("camera_id", ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True),
)


class EdgeNode(Base):
    __tablename__ = "edge_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    node_type: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    cameras: Mapped[list["Camera"]] = relationship(back_populates="edge_node")


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    edge_node_id: Mapped[int | None] = mapped_column(
        ForeignKey("edge_nodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_uri: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="idle", server_default="idle")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    config: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    frame_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frame_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    edge_node: Mapped[EdgeNode | None] = relationship(back_populates="cameras")
    groups: Mapped[list["CameraGroup"]] = relationship(secondary=camera_group_members, back_populates="cameras")
    stream_sessions: Mapped[list["StreamSession"]] = relationship(
        back_populates="camera",
        cascade="all, delete-orphan",
    )
    recording_segments: Mapped[list["RecordingSegment"]] = relationship(
        back_populates="camera",
        cascade="all, delete-orphan",
    )


class CameraGroup(Base):
    __tablename__ = "camera_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    cameras: Mapped[list[Camera]] = relationship(secondary=camera_group_members, back_populates="groups")


class StreamSession(Base):
    __tablename__ = "stream_sessions"
    __table_args__ = (UniqueConstraint("camera_id", "id", name="uq_stream_sessions_camera_id_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    health_state: Mapped[str] = mapped_column(String(32), nullable=False)
    reconnect_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    reconnect_backoff_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_source: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="stopped",
        server_default="stopped",
    )
    analysis_origin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    active_result_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    active_analysis_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    analysis_failure_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    analysis_failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    camera: Mapped[Camera] = relationship(back_populates="stream_sessions")
    recording_segments: Mapped[list["RecordingSegment"]] = relationship(
        back_populates="stream_session",
        cascade="all, delete-orphan",
        foreign_keys="RecordingSegment.stream_session_id",
    )


__all__ = ["Camera", "CameraGroup", "EdgeNode", "StreamSession", "camera_group_members"]
