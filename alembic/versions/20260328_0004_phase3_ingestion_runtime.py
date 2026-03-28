"""phase3 ingestion runtime session metadata"""

from alembic import op
import sqlalchemy as sa

revision = "20260328_0004"
down_revision = "20260328_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.add_column(sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("stream_sessions") as batch_op:
        batch_op.drop_column("last_heartbeat_at")
