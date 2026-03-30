from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base
from apps.api.realtime import REALTIME_EVENT_SEVERITIES, REALTIME_EVENT_SOURCES, REALTIME_FOCUS_MODES

realtime_focus_mode_enum = Enum(
    *REALTIME_FOCUS_MODES,
    name="realtime_focus_mode",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
realtime_event_source_enum = Enum(
    *REALTIME_EVENT_SOURCES,
    name="realtime_event_source",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
realtime_event_severity_enum = Enum(
    *REALTIME_EVENT_SEVERITIES,
    name="realtime_event_severity",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class RealtimeOperatorPreference(Base):
    __tablename__ = "realtime_operator_preferences"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    focus_mode: Mapped[str] = mapped_column(realtime_focus_mode_enum, nullable=False)
    locked_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True)
    last_manual_camera_id: Mapped[int | None] = mapped_column(
        ForeignKey("cameras.id", ondelete="SET NULL"),
        nullable=True,
    )
    auto_follow_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    last_manual_override_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_focus_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class PlatformRuntimeEvent(Base):
    __tablename__ = "platform_runtime_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=True, index=True)
    stream_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_kind: Mapped[str] = mapped_column(realtime_event_source_enum, nullable=False)
    severity: Mapped[str] = mapped_column(realtime_event_severity_enum, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    focus_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    focus_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


__all__ = [
    "PlatformRuntimeEvent",
    "RealtimeOperatorPreference",
    "realtime_event_severity_enum",
    "realtime_event_source_enum",
    "realtime_focus_mode_enum",
]
