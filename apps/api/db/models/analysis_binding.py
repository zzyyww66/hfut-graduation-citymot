from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base


class StreamAnalysisBinding(Base):
    __tablename__ = "stream_analysis_bindings"

    stream_session_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    active_result_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_result_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    active_analysis_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    binding_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    binding_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="stopped",
        server_default="stopped",
    )
    failure_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


__all__ = ["StreamAnalysisBinding"]
