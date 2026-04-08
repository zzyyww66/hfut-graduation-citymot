"""stream analysis binding state"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260406_0014"
down_revision = "20260403_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stream_analysis_bindings",
        sa.Column("stream_session_id", sa.Integer(), nullable=False),
        sa.Column("active_result_version_id", sa.Integer(), nullable=True),
        sa.Column("active_analysis_job_id", sa.Integer(), nullable=True),
        sa.Column("binding_source", sa.String(length=32), nullable=True),
        sa.Column(
            "binding_status",
            sa.String(length=32),
            nullable=False,
            server_default="stopped",
        ),
        sa.Column("failure_stage", sa.String(length=64), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["active_analysis_job_id"],
            ["analysis_jobs.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["active_result_version_id"],
            ["analysis_result_versions.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["stream_session_id"],
            ["stream_sessions.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("stream_session_id"),
    )
    op.execute(
        sa.text(
            """
            INSERT INTO stream_analysis_bindings (
                stream_session_id,
                active_result_version_id,
                active_analysis_job_id,
                binding_source,
                binding_status,
                failure_stage,
                failure_reason
            )
            SELECT
                id,
                active_result_version_id,
                active_analysis_job_id,
                analysis_origin,
                analysis_state,
                analysis_failure_stage,
                analysis_failure_reason
            FROM stream_sessions
            """
        )
    )


def downgrade() -> None:
    op.drop_table("stream_analysis_bindings")
