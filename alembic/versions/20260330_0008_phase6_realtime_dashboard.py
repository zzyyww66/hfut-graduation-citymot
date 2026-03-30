"""phase6 realtime dashboard foundations"""

from alembic import op
import sqlalchemy as sa

REALTIME_FOCUS_MODES = ("manual_locked", "manual_with_auto_follow", "auto_follow")
PLATFORM_RUNTIME_EVENT_SOURCES = ("platform",)
REALTIME_EVENT_SEVERITIES = ("info", "warning", "critical")

revision = "20260330_0008"
down_revision = "20260330_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "realtime_operator_preferences",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "focus_mode",
            sa.Enum(
                *REALTIME_FOCUS_MODES,
                name="realtime_focus_mode",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column("locked_camera_id", sa.Integer(), nullable=True),
        sa.Column("last_manual_camera_id", sa.Integer(), nullable=True),
        sa.Column("auto_follow_enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("last_manual_override_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_focus_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["locked_camera_id"], ["cameras.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["last_manual_camera_id"], ["cameras.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "platform_runtime_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=True),
        sa.Column("stream_session_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column(
            "source_kind",
            sa.Enum(
                *PLATFORM_RUNTIME_EVENT_SOURCES,
                name="platform_runtime_event_source",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.Enum(
                *REALTIME_EVENT_SEVERITIES,
                name="realtime_event_severity",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("focus_recommended", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("focus_reason", sa.String(length=255), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint(
            "stream_session_id IS NULL OR camera_id IS NOT NULL",
            name="platform_runtime_events_stream_session_requires_camera",
        ),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            name="fk_platform_runtime_events_camera_stream_session",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_platform_runtime_events_camera_id",
        "platform_runtime_events",
        ["camera_id"],
    )
    op.create_index(
        "ix_platform_runtime_events_stream_session_id",
        "platform_runtime_events",
        ["stream_session_id"],
    )
    op.create_index(
        "ix_platform_runtime_events_event_type",
        "platform_runtime_events",
        ["event_type"],
    )
    op.create_index(
        "ix_platform_runtime_events_occurred_at",
        "platform_runtime_events",
        ["occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_platform_runtime_events_occurred_at", table_name="platform_runtime_events")
    op.drop_index("ix_platform_runtime_events_event_type", table_name="platform_runtime_events")
    op.drop_index("ix_platform_runtime_events_stream_session_id", table_name="platform_runtime_events")
    op.drop_index("ix_platform_runtime_events_camera_id", table_name="platform_runtime_events")
    op.drop_table("platform_runtime_events")
    op.drop_table("realtime_operator_preferences")
