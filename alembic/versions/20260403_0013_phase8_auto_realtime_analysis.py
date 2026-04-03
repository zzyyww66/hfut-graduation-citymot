"""phase8 auto realtime analysis foundations"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260403_0013"
down_revision = "20260402_0012"
branch_labels = None
depends_on = None

_OLD_ANALYSIS_JOB_TYPE = sa.Enum(
    "offline_reanalysis",
    name="analysis_job_type",
    native_enum=False,
    create_constraint=True,
)
_NEW_ANALYSIS_JOB_TYPE = sa.Enum(
    "offline_reanalysis",
    "auto_startup",
    name="analysis_job_type",
    native_enum=False,
    create_constraint=True,
)


def upgrade() -> None:
    with op.batch_alter_table("analysis_jobs", recreate="always") as batch_op:
        batch_op.alter_column(
            "requested_by_user_id",
            existing_type=sa.Integer(),
            nullable=True,
        )
        batch_op.alter_column(
            "job_type",
            existing_type=_OLD_ANALYSIS_JOB_TYPE,
            type_=_NEW_ANALYSIS_JOB_TYPE,
            existing_nullable=False,
        )

    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.add_column(sa.Column("analysis_state", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("analysis_origin", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("active_result_version_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("active_analysis_job_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("analysis_failure_stage", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("analysis_failure_reason", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_stream_sessions_active_result_version_id",
            "analysis_result_versions",
            ["active_result_version_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_stream_sessions_active_analysis_job_id",
            "analysis_jobs",
            ["active_analysis_job_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.drop_constraint("fk_stream_sessions_active_analysis_job_id", type_="foreignkey")
        batch_op.drop_constraint("fk_stream_sessions_active_result_version_id", type_="foreignkey")
        batch_op.drop_column("analysis_failure_reason")
        batch_op.drop_column("analysis_failure_stage")
        batch_op.drop_column("active_analysis_job_id")
        batch_op.drop_column("active_result_version_id")
        batch_op.drop_column("analysis_origin")
        batch_op.drop_column("analysis_state")

    with op.batch_alter_table("analysis_jobs", recreate="always") as batch_op:
        batch_op.alter_column(
            "job_type",
            existing_type=_NEW_ANALYSIS_JOB_TYPE,
            type_=_OLD_ANALYSIS_JOB_TYPE,
            existing_nullable=False,
        )
        batch_op.alter_column(
            "requested_by_user_id",
            existing_type=sa.Integer(),
            nullable=False,
        )
