from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base
from apps.api.realtime import (
    PLATFORM_RUNTIME_EVENT_SOURCES,
    REALTIME_EVENT_SEVERITIES,
    REALTIME_FOCUS_MODES,
)

realtime_focus_mode_enum = Enum(
    *REALTIME_FOCUS_MODES,
    name="realtime_focus_mode",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
platform_runtime_event_source_enum = Enum(
    *PLATFORM_RUNTIME_EVENT_SOURCES,
    name="platform_runtime_event_source",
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


def _platform_runtime_event_signature_key(
    *,
    camera_id: int | None,
    stream_session_id: int | None,
    event_type: str,
    title: str,
    detail: str | None,
) -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "camera_id": camera_id,
                "stream_session_id": stream_session_id,
                "event_type": event_type,
                "title": title,
                "detail": detail,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _platform_runtime_event_signature_key_default(context) -> str:
    parameters = context.get_current_parameters()
    return _platform_runtime_event_signature_key(
        camera_id=parameters.get("camera_id"),
        stream_session_id=parameters.get("stream_session_id"),
        event_type=parameters["event_type"],
        title=parameters["title"],
        detail=parameters.get("detail"),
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
    __table_args__ = (
        CheckConstraint(
            "stream_session_id IS NULL OR camera_id IS NOT NULL",
            name="platform_runtime_events_stream_session_requires_camera",
        ),
        ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_platform_runtime_events_camera_stream_session",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=True, index=True)
    stream_session_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_kind: Mapped[str] = mapped_column(platform_runtime_event_source_enum, nullable=False)
    severity: Mapped[str] = mapped_column(realtime_event_severity_enum, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    signature_key: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=_platform_runtime_event_signature_key_default,
        index=True,
    )
    focus_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    focus_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PlatformRuntimeEventState(Base):
    __tablename__ = "platform_runtime_event_states"
    __table_args__ = (
        UniqueConstraint("signature_key"),
        CheckConstraint(
            "stream_session_id IS NULL OR camera_id IS NOT NULL",
            name="platform_runtime_event_states_stream_session_requires_camera",
        ),
        ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_platform_runtime_event_states_camera_stream_session",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=True, index=True)
    stream_session_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    latest_event_id: Mapped[int] = mapped_column(ForeignKey("platform_runtime_events.id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_kind: Mapped[str] = mapped_column(platform_runtime_event_source_enum, nullable=False)
    severity: Mapped[str] = mapped_column(realtime_event_severity_enum, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    signature_key: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=_platform_runtime_event_signature_key_default,
    )
    focus_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    focus_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    last_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


__all__ = [
    "PlatformRuntimeEvent",
    "PlatformRuntimeEventState",
    "RealtimeOperatorPreference",
    "realtime_event_severity_enum",
    "platform_runtime_event_source_enum",
    "realtime_focus_mode_enum",
]
