from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.analysis import ANALYSIS_JOB_RUN_STATUSES, ANALYSIS_JOB_STATUSES, ANALYSIS_JOB_TYPES
from apps.api.db.base import Base

analysis_job_type_enum = Enum(
    *ANALYSIS_JOB_TYPES,
    name="analysis_job_type",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
analysis_job_status_enum = Enum(
    *ANALYSIS_JOB_STATUSES,
    name="analysis_job_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
analysis_job_run_status_enum = Enum(
    *ANALYSIS_JOB_RUN_STATUSES,
    name="analysis_job_run_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(analysis_job_type_enum, nullable=False, index=True)
    status: Mapped[str] = mapped_column(analysis_job_status_enum, nullable=False, index=True)
    primary_camera_id: Mapped[int] = mapped_column(
        ForeignKey("cameras.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requested_camera_ids: Mapped[list[int]] = mapped_column(JSON, nullable=False)
    requested_anchor_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    base_result_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    target_result_version_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    requested_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    progress_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AnalysisJobRun(Base):
    __tablename__ = "analysis_job_runs"
    __table_args__ = (
        UniqueConstraint("analysis_job_id", "attempt_number", name="uq_analysis_job_runs_job_attempt"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_job_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(analysis_job_run_status_enum, nullable=False, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = [
    "AnalysisJob",
    "AnalysisJobRun",
    "analysis_job_run_status_enum",
    "analysis_job_status_enum",
    "analysis_job_type_enum",
]
