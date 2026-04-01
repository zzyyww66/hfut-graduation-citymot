"""phase7 history export persistence"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260401_0011"
down_revision = "20260401_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "history_export_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "export_kind",
            sa.Enum(
                "snapshot",
                "clip",
                name="history_export_kind",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("primary_camera_id", sa.Integer(), nullable=False),
        sa.Column("requested_camera_ids", sa.JSON(), nullable=False),
        sa.Column("anchor_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("include_overlays", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("result_version_id", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "processing",
                "ready",
                "failed",
                name="history_export_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["primary_camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["result_version_id"], ["analysis_result_versions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_history_export_jobs_requested_by_user_id",
        "history_export_jobs",
        ["requested_by_user_id"],
    )
    op.create_index("ix_history_export_jobs_export_kind", "history_export_jobs", ["export_kind"])
    op.create_index(
        "ix_history_export_jobs_primary_camera_id",
        "history_export_jobs",
        ["primary_camera_id"],
    )
    op.create_index("ix_history_export_jobs_anchor_at", "history_export_jobs", ["anchor_at"])
    op.create_index(
        "ix_history_export_jobs_result_version_id",
        "history_export_jobs",
        ["result_version_id"],
    )
    op.create_index("ix_history_export_jobs_status", "history_export_jobs", ["status"])
    op.create_table(
        "history_export_assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("export_job_id", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["export_job_id"], ["history_export_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_history_export_assets_export_job_id",
        "history_export_assets",
        ["export_job_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_history_export_assets_export_job_id", table_name="history_export_assets")
    op.drop_index("ix_history_export_jobs_status", table_name="history_export_jobs")
    op.drop_index("ix_history_export_jobs_result_version_id", table_name="history_export_jobs")
    op.drop_index("ix_history_export_jobs_anchor_at", table_name="history_export_jobs")
    op.drop_index("ix_history_export_jobs_primary_camera_id", table_name="history_export_jobs")
    op.drop_index("ix_history_export_jobs_export_kind", table_name="history_export_jobs")
    op.drop_index("ix_history_export_jobs_requested_by_user_id", table_name="history_export_jobs")
    op.drop_table("history_export_assets")
    op.drop_table("history_export_jobs")
