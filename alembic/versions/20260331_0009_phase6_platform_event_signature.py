"""phase6 platform runtime event signature key"""

from __future__ import annotations

import hashlib
import json

from alembic import op
import sqlalchemy as sa


revision = "20260331_0009"
down_revision = "20260330_0008"
branch_labels = None
depends_on = None


def _platform_runtime_event_signature_key(
    *,
    camera_id: int | None,
    stream_session_id: int | None,
    event_type: str,
    title: str,
    detail: str | None,
) -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "camera_id": camera_id,
                "stream_session_id": stream_session_id,
                "event_type": event_type,
                "title": title,
                "detail": detail,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _backfill_platform_runtime_event_signature_keys() -> None:
    bind = op.get_bind()
    platform_runtime_events = sa.table(
        "platform_runtime_events",
        sa.column("id", sa.Integer()),
        sa.column("camera_id", sa.Integer()),
        sa.column("stream_session_id", sa.Integer()),
        sa.column("event_type", sa.String(length=64)),
        sa.column("title", sa.String(length=255)),
        sa.column("detail", sa.Text()),
        sa.column("occurred_at", sa.DateTime(timezone=True)),
        sa.column("signature_key", sa.String(length=64)),
    )

    rows = bind.execute(
        sa.select(
            platform_runtime_events.c.id,
            platform_runtime_events.c.camera_id,
            platform_runtime_events.c.stream_session_id,
            platform_runtime_events.c.event_type,
            platform_runtime_events.c.title,
            platform_runtime_events.c.detail,
            platform_runtime_events.c.occurred_at,
        ).order_by(platform_runtime_events.c.occurred_at.asc(), platform_runtime_events.c.id.asc())
    ).mappings()

    signature_rows: dict[str, dict[str, object]] = {}
    duplicate_ids: list[int] = []
    for row in rows:
        signature_key = _platform_runtime_event_signature_key(
            camera_id=row["camera_id"],
            stream_session_id=row["stream_session_id"],
            event_type=row["event_type"],
            title=row["title"],
            detail=row["detail"],
        )
        current = signature_rows.get(signature_key)
        if current is None or (row["occurred_at"], row["id"]) > (current["occurred_at"], current["id"]):
            if current is not None:
                duplicate_ids.append(int(current["id"]))
            signature_rows[signature_key] = dict(row)
            signature_rows[signature_key]["signature_key"] = signature_key
            continue

        duplicate_ids.append(int(row["id"]))

    for row in signature_rows.values():
        bind.execute(
            platform_runtime_events.update()
            .where(platform_runtime_events.c.id == row["id"])
            .values(signature_key=row["signature_key"])
        )

    if duplicate_ids:
        bind.execute(
            platform_runtime_events.delete().where(platform_runtime_events.c.id.in_(sorted(set(duplicate_ids))))
        )


def upgrade() -> None:
    with op.batch_alter_table("platform_runtime_events") as batch_op:
        batch_op.add_column(sa.Column("signature_key", sa.String(length=64), nullable=True))

    _backfill_platform_runtime_event_signature_keys()

    with op.batch_alter_table("platform_runtime_events") as batch_op:
        batch_op.alter_column("signature_key", existing_type=sa.String(length=64), nullable=False)
        batch_op.create_unique_constraint("uq_platform_runtime_events_signature_key", ["signature_key"])


def downgrade() -> None:
    with op.batch_alter_table("platform_runtime_events") as batch_op:
        batch_op.drop_constraint("uq_platform_runtime_events_signature_key", type_="unique")
        batch_op.drop_column("signature_key")
