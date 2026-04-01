from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base
from apps.api.history import HISTORY_EXPORT_KINDS, HISTORY_EXPORT_STATUSES

history_export_kind_enum = Enum(
    *HISTORY_EXPORT_KINDS,
    name="history_export_kind",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
history_export_status_enum = Enum(
    *HISTORY_EXPORT_STATUSES,
    name="history_export_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class HistoryExportJob(Base):
    __tablename__ = "history_export_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    export_kind: Mapped[str] = mapped_column(history_export_kind_enum, nullable=False, index=True)
    primary_camera_id: Mapped[int] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requested_camera_ids: Mapped[list[int]] = mapped_column(JSON, nullable=False)
    anchor_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    include_overlays: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    result_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(history_export_status_enum, nullable=False, index=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class HistoryExportAsset(Base):
    __tablename__ = "history_export_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    export_job_id: Mapped[int] = mapped_column(
        ForeignKey("history_export_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        unique=True,
    )
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = [
    "HistoryExportAsset",
    "HistoryExportJob",
    "history_export_kind_enum",
    "history_export_status_enum",
]
