"""add behavior event types to track_event_type constraint"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260410_0016"
down_revision = "20260409_0015"
branch_labels = None
depends_on = None

OLD_TYPES = ("region_entry", "region_exit", "line_crossing", "dwell")
NEW_TYPES = (
    "region_entry", "region_exit", "line_crossing", "dwell",
    "wandering", "sudden_running", "panic_dispersal", "abnormal_gathering",
)


def _check_expr(types: tuple[str, ...]) -> str:
    return " OR ".join(f"event_type = '{t}'" for t in types)


_CHECK_NAME = "ck_track_events_track_event_type"


def upgrade() -> None:
    # Widen the column to fit longer event type names like "abnormal_gathering"
    # and swap the CHECK constraint to include the new behavior types. Wrapping
    # the operations in ``batch_alter_table`` lets SQLite emulate ALTER COLUMN
    # TYPE + DROP CONSTRAINT via the copy-and-rename pattern while PostgreSQL
    # executes the equivalent native DDL directly. ``op.f(...)`` keeps the
    # naming convention from re-applying the ``ck_<table>_`` prefix that the
    # original constraint already carries.
    with op.batch_alter_table("track_events") as batch_op:
        batch_op.drop_constraint(op.f(_CHECK_NAME), type_="check")
        batch_op.alter_column(
            "event_type", type_=sa.String(32), existing_type=sa.String(13)
        )
        batch_op.create_check_constraint(
            op.f(_CHECK_NAME), _check_expr(NEW_TYPES)
        )


def downgrade() -> None:
    with op.batch_alter_table("track_events") as batch_op:
        batch_op.drop_constraint(op.f(_CHECK_NAME), type_="check")
        batch_op.alter_column(
            "event_type", type_=sa.String(13), existing_type=sa.String(32)
        )
        batch_op.create_check_constraint(
            op.f(_CHECK_NAME), _check_expr(OLD_TYPES)
        )
