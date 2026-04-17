"""phase 9 event rules and statistics"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260409_0015"
down_revision = "20260406_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "region_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "rule_type",
            sa.Enum("region", "line", name="region_rule_type", native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("geometry", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("active", "disabled", name="region_rule_status", native_enum=False, create_constraint=True),
            nullable=False,
            server_default="active",
        ),
        sa.Column("config", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_region_rules_camera_id", "region_rules", ["camera_id"])

    op.create_table(
        "track_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("analysis_result_version_id", sa.Integer(), nullable=False),
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column(
            "event_type",
            sa.Enum(
                "region_entry", "region_exit", "line_crossing", "dwell",
                name="track_event_type", native_enum=False, create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["analysis_result_version_id"], ["analysis_result_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_session_id"], ["stream_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["region_rules.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            ondelete="CASCADE",
            name="fk_track_events_camera_stream_session",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "analysis_result_version_id", "camera_id", "stream_session_id",
            "rule_id", "track_id", "event_type", "occurred_at",
            name="uq_track_events_version_camera_session_rule_track_type_time",
        ),
    )
    op.create_index("ix_track_events_camera_id", "track_events", ["camera_id"])
    op.create_index("ix_track_events_analysis_result_version_id", "track_events", ["analysis_result_version_id"])
    op.create_index("ix_track_events_stream_session_id", "track_events", ["stream_session_id"])
    op.create_index("ix_track_events_rule_id", "track_events", ["rule_id"])
    op.create_index("ix_track_events_track_id", "track_events", ["track_id"])
    op.create_index("ix_track_events_event_type", "track_events", ["event_type"])
    op.create_index("ix_track_events_occurred_at", "track_events", ["occurred_at"])

    op.create_table(
        "statistics_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column(
            "bucket_type",
            sa.Enum("hourly", "daily", name="statistics_bucket_type", native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bucket_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pedestrian_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("region_entry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("line_crossing_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("dwell_event_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_event_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("avg_dwell_seconds", sa.Float(), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "camera_id", "bucket_type", "bucket_start",
            name="uq_statistics_snapshots_camera_bucket_type_start",
        ),
    )
    op.create_index("ix_statistics_snapshots_camera_id", "statistics_snapshots", ["camera_id"])
    op.create_index("ix_statistics_snapshots_bucket_start", "statistics_snapshots", ["bucket_start"])


def downgrade() -> None:
    op.drop_table("statistics_snapshots")
    op.drop_table("track_events")
    op.drop_table("region_rules")
