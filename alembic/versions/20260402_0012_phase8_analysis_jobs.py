"""phase8 analysis job persistence"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260402_0012"
down_revision = "20260401_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analysis_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "job_type",
            sa.Enum(
                "offline_reanalysis",
                name="analysis_job_type",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "processing",
                "succeeded",
                "failed",
                name="analysis_job_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("primary_camera_id", sa.Integer(), nullable=False),
        sa.Column("requested_camera_ids", sa.JSON(), nullable=False),
        sa.Column("requested_anchor_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("base_result_version_id", sa.Integer(), nullable=True),
        sa.Column("target_result_version_id", sa.Integer(), nullable=False),
        sa.Column("requested_note", sa.String(length=255), nullable=True),
        sa.Column("progress_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("failure_stage", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["primary_camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["base_result_version_id"], ["analysis_result_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["target_result_version_id"], ["analysis_result_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("target_result_version_id"),
    )
    op.create_index("ix_analysis_jobs_requested_by_user_id", "analysis_jobs", ["requested_by_user_id"])
    op.create_index("ix_analysis_jobs_job_type", "analysis_jobs", ["job_type"])
    op.create_index("ix_analysis_jobs_status", "analysis_jobs", ["status"])
    op.create_index("ix_analysis_jobs_primary_camera_id", "analysis_jobs", ["primary_camera_id"])
    op.create_index("ix_analysis_jobs_requested_anchor_at", "analysis_jobs", ["requested_anchor_at"])
    op.create_index("ix_analysis_jobs_base_result_version_id", "analysis_jobs", ["base_result_version_id"])
    op.create_index("ix_analysis_jobs_target_result_version_id", "analysis_jobs", ["target_result_version_id"])

    op.create_table(
        "analysis_job_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("analysis_job_id", sa.Integer(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "processing",
                "succeeded",
                "failed",
                name="analysis_job_run_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("failure_stage", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["analysis_job_id"], ["analysis_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("analysis_job_id", "attempt_number", name="uq_analysis_job_runs_job_attempt"),
    )
    op.create_index("ix_analysis_job_runs_analysis_job_id", "analysis_job_runs", ["analysis_job_id"])
    op.create_index("ix_analysis_job_runs_status", "analysis_job_runs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_analysis_job_runs_status", table_name="analysis_job_runs")
    op.drop_index("ix_analysis_job_runs_analysis_job_id", table_name="analysis_job_runs")
    op.drop_table("analysis_job_runs")
    op.drop_index("ix_analysis_jobs_target_result_version_id", table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_base_result_version_id", table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_requested_anchor_at", table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_primary_camera_id", table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_status", table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_job_type", table_name="analysis_jobs")
    op.drop_index("ix_analysis_jobs_requested_by_user_id", table_name="analysis_jobs")
    op.drop_table("analysis_jobs")
