"""phase5 result ingest diagnostics"""

from alembic import op
import sqlalchemy as sa


revision = "20260330_0007"
down_revision = "20260330_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("result_ingest_batches") as batch_op:
        batch_op.add_column(sa.Column("conflict_count", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("failed_delivery_count", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("last_error_detail", sa.String(length=512), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("result_ingest_batches") as batch_op:
        batch_op.drop_column("last_error_detail")
        batch_op.drop_column("failed_delivery_count")
        batch_op.drop_column("conflict_count")
