from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base
from apps.api.results import INGEST_BATCH_STATUSES, RESULT_ALIGNMENT_STATUSES, RESULT_SOURCE_TYPES

ingest_batch_status_enum = Enum(
    *INGEST_BATCH_STATUSES,
    name="ingest_batch_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
result_alignment_status_enum = Enum(
    *RESULT_ALIGNMENT_STATUSES,
    name="result_alignment_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
result_source_type_enum = Enum(
    *RESULT_SOURCE_TYPES,
    name="result_source_type",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class AnalysisResultVersion(Base):
    __tablename__ = "analysis_result_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    source_type: Mapped[str] = mapped_column(result_source_type_enum, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ResultIngestBatch(Base):
    __tablename__ = "result_ingest_batches"
    __table_args__ = (
        ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_result_ingest_batches_camera_stream_session",
        ),
        UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "batch_sequence",
            name="uq_result_ingest_batches_version_camera_session_sequence",
        ),
        UniqueConstraint(
            "id",
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            name="uq_result_ingest_batches_id_version_camera_session",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dataset_slug: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    batch_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_frame_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    duplicate_delivery_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    conflict_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failed_delivery_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    alignment_warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(ingest_batch_status_enum, nullable=False)
    last_error_detail: Mapped[str | None] = mapped_column(String(512), nullable=True)
    last_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FrameResult(Base):
    __tablename__ = "frame_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ingest_batch_id", "analysis_result_version_id", "camera_id", "stream_session_id"],
            [
                "result_ingest_batches.id",
                "result_ingest_batches.analysis_result_version_id",
                "result_ingest_batches.camera_id",
                "result_ingest_batches.stream_session_id",
            ],
            ondelete="CASCADE",
            name="fk_frame_results_ingest_batch_identity",
        ),
        ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_frame_results_camera_stream_session",
        ),
        UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "absolute_timestamp",
            "source_frame_index",
            name="uq_frame_results_version_camera_session_timestamp_frame",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ingest_batch_id: Mapped[int] = mapped_column(
        nullable=False,
        index=True,
    )
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dataset_slug: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source_frame_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_timestamp_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    absolute_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    alignment_status: Mapped[str] = mapped_column(result_alignment_status_enum, nullable=False)
    raw_detections: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    raw_events: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TrackObservation(Base):
    __tablename__ = "track_observations"
    __table_args__ = (
        UniqueConstraint(
            "frame_result_id",
            "track_id",
            name="uq_track_observations_frame_result_track",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    frame_result_id: Mapped[int] = mapped_column(
        ForeignKey("frame_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    track_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    class_id: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_x1: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_y1: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_x2: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_y2: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TrackPoint(Base):
    __tablename__ = "track_points"
    __table_args__ = (
        ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_track_points_camera_stream_session",
        ),
        UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "track_id",
            "absolute_timestamp",
            name="uq_track_points_version_camera_session_track_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    track_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    absolute_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    anchor_x: Mapped[float] = mapped_column(Float, nullable=False)
    anchor_y: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


__all__ = [
    "AnalysisResultVersion",
    "FrameResult",
    "ResultIngestBatch",
    "TrackObservation",
    "TrackPoint",
    "ingest_batch_status_enum",
    "result_alignment_status_enum",
    "result_source_type_enum",
]
