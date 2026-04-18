"""add hls_precomputed_at to recording_segments

Lets the recording post-processor mark a segment as having its tile /
primary transport streams materialised up front. Request-path replays
can then skip the ffmpeg reconvert when the precomputed artefacts are
still on disk.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260418_0018"
down_revision = "20260418_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "recording_segments",
        sa.Column("hls_precomputed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("recording_segments", "hls_precomputed_at")
