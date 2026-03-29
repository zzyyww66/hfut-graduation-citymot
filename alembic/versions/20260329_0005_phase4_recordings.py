"""phase4 recording segment schema"""

from alembic import op
import sqlalchemy as sa

RECORDING_SEGMENT_STATUSES = ("writing", "finalized", "partial", "failed", "expired")
RECORDING_INTEGRITY_FLAGS = ("ok", "truncated", "missing_file", "corrupt")

revision = "20260329_0005"
down_revision = "20260328_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.create_unique_constraint("uq_stream_sessions_camera_id_id", ["camera_id", "id"])

    op.create_table(
        "recording_segments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("camera_id", sa.Integer(), sa.ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "stream_session_id",
            sa.Integer(),
            sa.ForeignKey("stream_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("start_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("local_path", sa.Text(), nullable=False),
        sa.Column("container", sa.String(length=32), nullable=False),
        sa.Column("codec", sa.String(length=32), nullable=False),
        sa.Column("fps", sa.Float(), nullable=False),
        sa.Column("frame_count", sa.Integer(), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                *RECORDING_SEGMENT_STATUSES,
                name="recording_segment_status",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "integrity_flag",
            sa.Enum(
                *RECORDING_INTEGRITY_FLAGS,
                name="recording_integrity_flag",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            name="fk_recording_segments_camera_stream_session",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "stream_session_id",
            "segment_index",
            name="uq_recording_segments_stream_session_id_segment_index",
        ),
    )
    op.create_index("ix_recording_segments_camera_id", "recording_segments", ["camera_id"])
    op.create_index("ix_recording_segments_stream_session_id", "recording_segments", ["stream_session_id"])
    op.create_index("ix_recording_segments_start_timestamp", "recording_segments", ["start_timestamp"])
    op.create_index("ix_recording_segments_end_timestamp", "recording_segments", ["end_timestamp"])
    op.create_index("ix_recording_segments_retention_expires_at", "recording_segments", ["retention_expires_at"])


def downgrade() -> None:
    op.drop_index("ix_recording_segments_retention_expires_at", table_name="recording_segments")
    op.drop_index("ix_recording_segments_end_timestamp", table_name="recording_segments")
    op.drop_index("ix_recording_segments_start_timestamp", table_name="recording_segments")
    op.drop_index("ix_recording_segments_stream_session_id", table_name="recording_segments")
    op.drop_index("ix_recording_segments_camera_id", table_name="recording_segments")
    op.drop_table("recording_segments")
    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.drop_constraint("uq_stream_sessions_camera_id_id", type_="unique")
