from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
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
from apps.api.events import (
    REGION_RULE_STATUSES,
    REGION_RULE_TYPES,
    STATISTICS_BUCKET_TYPES,
    TRACK_EVENT_TYPES,
)

region_rule_type_enum = Enum(
    *REGION_RULE_TYPES,
    name="region_rule_type",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
region_rule_status_enum = Enum(
    *REGION_RULE_STATUSES,
    name="region_rule_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
track_event_type_enum = Enum(
    *TRACK_EVENT_TYPES,
    name="track_event_type",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
statistics_bucket_type_enum = Enum(
    *STATISTICS_BUCKET_TYPES,
    name="statistics_bucket_type",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class RegionRule(Base):
    __tablename__ = "region_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_type: Mapped[str] = mapped_column(region_rule_type_enum, nullable=False)
    geometry: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(region_rule_status_enum, nullable=False, default="active", server_default="active")
    config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class TrackEvent(Base):
    __tablename__ = "track_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_track_events_camera_stream_session",
        ),
        UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "rule_id",
            "track_id",
            "event_type",
            "occurred_at",
            name="uq_track_events_version_camera_session_rule_track_type_time",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    analysis_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    rule_id: Mapped[int] = mapped_column(ForeignKey("region_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    track_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(track_event_type_enum, nullable=False, index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class StatisticsSnapshot(Base):
    __tablename__ = "statistics_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "camera_id",
            "bucket_type",
            "bucket_start",
            name="uq_statistics_snapshots_camera_bucket_type_start",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    bucket_type: Mapped[str] = mapped_column(statistics_bucket_type_enum, nullable=False)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    bucket_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pedestrian_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    region_entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    line_crossing_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    dwell_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    total_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    avg_dwell_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


__all__ = [
    "RegionRule",
    "StatisticsSnapshot",
    "TrackEvent",
    "region_rule_status_enum",
    "region_rule_type_enum",
    "statistics_bucket_type_enum",
    "track_event_type_enum",
]
