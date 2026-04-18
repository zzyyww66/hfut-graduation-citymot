from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from apps.api.db.base import Base
from apps.api.recordings import RECORDING_INTEGRITY_FLAGS, RECORDING_SEGMENT_STATUSES


recording_segment_status_enum = Enum(
    *RECORDING_SEGMENT_STATUSES,
    name="recording_segment_status",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)
recording_integrity_flag_enum = Enum(
    *RECORDING_INTEGRITY_FLAGS,
    name="recording_integrity_flag",
    native_enum=False,
    create_constraint=True,
    validate_strings=True,
)


class RecordingSegment(Base):
    __tablename__ = "recording_segments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_recording_segments_camera_stream_session",
        ),
        UniqueConstraint(
            "stream_session_id",
            "segment_index",
            name="uq_recording_segments_stream_session_id_segment_index",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True)
    stream_session_id: Mapped[int] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    local_path: Mapped[str] = mapped_column(Text, nullable=False)
    container: Mapped[str] = mapped_column(String(32), nullable=False)
    codec: Mapped[str] = mapped_column(String(32), nullable=False)
    fps: Mapped[float] = mapped_column(Float, nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(recording_segment_status_enum, nullable=False)
    integrity_flag: Mapped[str] = mapped_column(recording_integrity_flag_enum, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    retention_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    hls_precomputed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    camera: Mapped["Camera"] = relationship(back_populates="recording_segments")
    stream_session: Mapped["StreamSession"] = relationship(
        back_populates="recording_segments",
        foreign_keys=[stream_session_id],
    )

    @validates("stream_session")
    def _sync_camera_from_stream_session(self, key: str, stream_session: "StreamSession | None") -> "StreamSession | None":
        del key
        if stream_session is None:
            return None

        stream_session_state = inspect(stream_session)
        if "camera" not in stream_session_state.unloaded and stream_session.camera is not None:
            self.camera = stream_session.camera
        elif stream_session.camera_id is not None:
            self.camera_id = stream_session.camera_id

        return stream_session


__all__ = ["RecordingSegment"]
