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


def upgrade() -> None:
    # Widen the column to fit longer event type names like "abnormal_gathering"
    op.alter_column("track_events", "event_type", type_=sa.String(32), existing_type=sa.String(13))
    op.execute(sa.text("ALTER TABLE track_events DROP CONSTRAINT ck_track_events_track_event_type"))
    op.execute(sa.text(
        f"ALTER TABLE track_events ADD CONSTRAINT ck_track_events_track_event_type CHECK ({_check_expr(NEW_TYPES)})"
    ))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE track_events DROP CONSTRAINT ck_track_events_track_event_type"))
    op.execute(sa.text(
        f"ALTER TABLE track_events ADD CONSTRAINT ck_track_events_track_event_type CHECK ({_check_expr(OLD_TYPES)})"
    ))
