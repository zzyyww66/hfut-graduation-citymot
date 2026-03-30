"""phase5 structured result schema"""

from alembic import op
import sqlalchemy as sa

INGEST_BATCH_STATUSES = ("accepted", "duplicate_ignored", "conflict", "failed")
RESULT_ALIGNMENT_STATUSES = ("aligned", "unaligned")
RESULT_SOURCE_TYPES = ("realtime", "offline_reanalysis")

revision = "20260330_0006"
down_revision = "20260329_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analysis_result_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column(
            "source_type",
            sa.Enum(
                *RESULT_SOURCE_TYPES,
                name="result_source_type",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_analysis_result_versions_slug", "analysis_result_versions", ["slug"])
    op.create_index("ix_analysis_result_versions_source_type", "analysis_result_versions", ["source_type"])
    op.bulk_insert(
        sa.table(
            "analysis_result_versions",
            sa.column("slug", sa.String(length=64)),
            sa.column("source_type", sa.String(length=64)),
            sa.column("display_name", sa.String(length=128)),
            sa.column("is_active", sa.Boolean()),
        ),
        [
            {
                "slug": "realtime",
                "source_type": "realtime",
                "display_name": "Realtime",
                "is_active": True,
            }
        ],
    )

    op.create_table(
        "result_ingest_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("analysis_result_version_id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("dataset_slug", sa.String(length=128), nullable=False),
        sa.Column("batch_sequence", sa.Integer(), nullable=False),
        sa.Column("payload_checksum", sa.String(length=64), nullable=False),
        sa.Column("dataset_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("frame_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_frame_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_delivery_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("alignment_warning_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "status",
            sa.Enum(
                *INGEST_BATCH_STATUSES,
                name="ingest_batch_status",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["analysis_result_version_id"], ["analysis_result_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_session_id"], ["stream_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            name="fk_result_ingest_batches_camera_stream_session",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "batch_sequence",
            name="uq_result_ingest_batches_version_camera_session_sequence",
        ),
        sa.UniqueConstraint(
            "id",
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            name="uq_result_ingest_batches_id_version_camera_session",
        ),
    )
    op.create_index(
        "ix_result_ingest_batches_analysis_result_version_id",
        "result_ingest_batches",
        ["analysis_result_version_id"],
    )
    op.create_index("ix_result_ingest_batches_camera_id", "result_ingest_batches", ["camera_id"])
    op.create_index("ix_result_ingest_batches_stream_session_id", "result_ingest_batches", ["stream_session_id"])
    op.create_index("ix_result_ingest_batches_dataset_slug", "result_ingest_batches", ["dataset_slug"])

    op.create_table(
        "frame_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("analysis_result_version_id", sa.Integer(), nullable=False),
        sa.Column("ingest_batch_id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("dataset_slug", sa.String(length=128), nullable=False),
        sa.Column("source_frame_index", sa.Integer(), nullable=False),
        sa.Column("source_timestamp_ms", sa.Integer(), nullable=False),
        sa.Column("absolute_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "alignment_status",
            sa.Enum(
                *RESULT_ALIGNMENT_STATUSES,
                name="result_alignment_status",
                native_enum=False,
                create_constraint=True,
                validate_strings=True,
            ),
            nullable=False,
        ),
        sa.Column("raw_detections", sa.JSON(), nullable=False),
        sa.Column("raw_events", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["analysis_result_version_id"], ["analysis_result_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_session_id"], ["stream_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["ingest_batch_id", "analysis_result_version_id", "camera_id", "stream_session_id"],
            [
                "result_ingest_batches.id",
                "result_ingest_batches.analysis_result_version_id",
                "result_ingest_batches.camera_id",
                "result_ingest_batches.stream_session_id",
            ],
            name="fk_frame_results_ingest_batch_identity",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            name="fk_frame_results_camera_stream_session",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "absolute_timestamp",
            "source_frame_index",
            name="uq_frame_results_version_camera_session_timestamp_frame",
        ),
    )
    op.create_index("ix_frame_results_analysis_result_version_id", "frame_results", ["analysis_result_version_id"])
    op.create_index("ix_frame_results_ingest_batch_id", "frame_results", ["ingest_batch_id"])
    op.create_index("ix_frame_results_camera_id", "frame_results", ["camera_id"])
    op.create_index("ix_frame_results_stream_session_id", "frame_results", ["stream_session_id"])
    op.create_index("ix_frame_results_dataset_slug", "frame_results", ["dataset_slug"])
    op.create_index("ix_frame_results_absolute_timestamp", "frame_results", ["absolute_timestamp"])

    op.create_table(
        "track_observations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("frame_result_id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("class_id", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("bbox_x1", sa.Float(), nullable=False),
        sa.Column("bbox_y1", sa.Float(), nullable=False),
        sa.Column("bbox_x2", sa.Float(), nullable=False),
        sa.Column("bbox_y2", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["frame_result_id"], ["frame_results.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "frame_result_id",
            "track_id",
            name="uq_track_observations_frame_result_track",
        ),
    )
    op.create_index("ix_track_observations_frame_result_id", "track_observations", ["frame_result_id"])
    op.create_index("ix_track_observations_track_id", "track_observations", ["track_id"])

    op.create_table(
        "track_points",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("analysis_result_version_id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("absolute_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("anchor_x", sa.Float(), nullable=False),
        sa.Column("anchor_y", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["analysis_result_version_id"], ["analysis_result_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_session_id"], ["stream_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            name="fk_track_points_camera_stream_session",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "analysis_result_version_id",
            "camera_id",
            "stream_session_id",
            "track_id",
            "absolute_timestamp",
            name="uq_track_points_version_camera_session_track_timestamp",
        ),
    )
    op.create_index("ix_track_points_analysis_result_version_id", "track_points", ["analysis_result_version_id"])
    op.create_index("ix_track_points_camera_id", "track_points", ["camera_id"])
    op.create_index("ix_track_points_stream_session_id", "track_points", ["stream_session_id"])
    op.create_index("ix_track_points_track_id", "track_points", ["track_id"])
    op.create_index("ix_track_points_absolute_timestamp", "track_points", ["absolute_timestamp"])


def downgrade() -> None:
    op.drop_index("ix_track_points_absolute_timestamp", table_name="track_points")
    op.drop_index("ix_track_points_track_id", table_name="track_points")
    op.drop_index("ix_track_points_stream_session_id", table_name="track_points")
    op.drop_index("ix_track_points_camera_id", table_name="track_points")
    op.drop_index("ix_track_points_analysis_result_version_id", table_name="track_points")
    op.drop_table("track_points")

    op.drop_index("ix_track_observations_track_id", table_name="track_observations")
    op.drop_index("ix_track_observations_frame_result_id", table_name="track_observations")
    op.drop_table("track_observations")

    op.drop_index("ix_frame_results_absolute_timestamp", table_name="frame_results")
    op.drop_index("ix_frame_results_dataset_slug", table_name="frame_results")
    op.drop_index("ix_frame_results_stream_session_id", table_name="frame_results")
    op.drop_index("ix_frame_results_camera_id", table_name="frame_results")
    op.drop_index("ix_frame_results_ingest_batch_id", table_name="frame_results")
    op.drop_index("ix_frame_results_analysis_result_version_id", table_name="frame_results")
    op.drop_table("frame_results")

    op.drop_index("ix_result_ingest_batches_dataset_slug", table_name="result_ingest_batches")
    op.drop_index("ix_result_ingest_batches_stream_session_id", table_name="result_ingest_batches")
    op.drop_index("ix_result_ingest_batches_camera_id", table_name="result_ingest_batches")
    op.drop_index("ix_result_ingest_batches_analysis_result_version_id", table_name="result_ingest_batches")
    op.drop_table("result_ingest_batches")

    op.drop_index("ix_analysis_result_versions_source_type", table_name="analysis_result_versions")
    op.drop_index("ix_analysis_result_versions_slug", table_name="analysis_result_versions")
    op.drop_table("analysis_result_versions")
