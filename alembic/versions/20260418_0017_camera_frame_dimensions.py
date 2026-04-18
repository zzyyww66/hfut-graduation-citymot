"""add frame_width / frame_height to cameras

Persists the source video resolution on the camera row so request-path
overlay queries no longer need to fork an ffprobe process. Both columns
are nullable so existing rows upgrade cleanly; backend bootstrap
(apps/api/bootstrap/camera_resolutions.py) is responsible for populating
them after the migration runs.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260418_0017"
down_revision = "20260410_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cameras", sa.Column("frame_width", sa.Integer(), nullable=True))
    op.add_column("cameras", sa.Column("frame_height", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("cameras", "frame_height")
    op.drop_column("cameras", "frame_width")
