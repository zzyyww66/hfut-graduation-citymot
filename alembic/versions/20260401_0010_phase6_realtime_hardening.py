"""phase6 realtime infrastructure hardening"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260401_0010"
down_revision = "20260331_0009"
branch_labels = None
depends_on = None


def _backfill_platform_runtime_event_states() -> None:
    bind = op.get_bind()
    platform_runtime_events = sa.table(
        "platform_runtime_events",
        sa.column("id", sa.Integer()),
        sa.column("camera_id", sa.Integer()),
        sa.column("stream_session_id", sa.Integer()),
        sa.column("event_type", sa.String(length=64)),
        sa.column("source_kind", sa.String(length=32)),
        sa.column("severity", sa.String(length=32)),
        sa.column("title", sa.String(length=255)),
        sa.column("detail", sa.Text()),
        sa.column("signature_key", sa.String(length=64)),
        sa.column("focus_recommended", sa.Boolean()),
        sa.column("focus_reason", sa.String(length=255)),
        sa.column("occurred_at", sa.DateTime(timezone=True)),
    )
    platform_runtime_event_states = sa.table(
        "platform_runtime_event_states",
        sa.column("camera_id", sa.Integer()),
        sa.column("stream_session_id", sa.Integer()),
        sa.column("latest_event_id", sa.Integer()),
        sa.column("event_type", sa.String(length=64)),
        sa.column("source_kind", sa.String(length=32)),
        sa.column("severity", sa.String(length=32)),
        sa.column("title", sa.String(length=255)),
        sa.column("detail", sa.Text()),
        sa.column("signature_key", sa.String(length=64)),
        sa.column("focus_recommended", sa.Boolean()),
        sa.column("focus_reason", sa.String(length=255)),
        sa.column("first_occurred_at", sa.DateTime(timezone=True)),
        sa.column("last_observed_at", sa.DateTime(timezone=True)),
    )

    latest_rows = bind.execute(
        sa.select(
            platform_runtime_events.c.id,
            platform_runtime_events.c.camera_id,
            platform_runtime_events.c.stream_session_id,
            platform_runtime_events.c.event_type,
            platform_runtime_events.c.source_kind,
            platform_runtime_events.c.severity,
            platform_runtime_events.c.title,
            platform_runtime_events.c.detail,
            platform_runtime_events.c.signature_key,
            platform_runtime_events.c.focus_recommended,
            platform_runtime_events.c.focus_reason,
            platform_runtime_events.c.occurred_at,
        ).order_by(platform_runtime_events.c.occurred_at.asc(), platform_runtime_events.c.id.asc())
    ).mappings()

    rows_by_signature: dict[str, dict[str, object]] = {}
    for row in latest_rows:
        rows_by_signature[str(row["signature_key"])] = dict(row)

    for row in rows_by_signature.values():
        bind.execute(
            platform_runtime_event_states.insert().values(
                camera_id=row["camera_id"],
                stream_session_id=row["stream_session_id"],
                latest_event_id=row["id"],
                event_type=row["event_type"],
                source_kind=row["source_kind"],
                severity=row["severity"],
                title=row["title"],
                detail=row["detail"],
                signature_key=row["signature_key"],
                focus_recommended=row["focus_recommended"],
                focus_reason=row["focus_reason"],
                first_occurred_at=row["occurred_at"],
                last_observed_at=row["occurred_at"],
            )
        )


def _dedupe_platform_runtime_events_for_downgrade() -> None:
    bind = op.get_bind()
    platform_runtime_events = sa.table(
        "platform_runtime_events",
        sa.column("id", sa.Integer()),
        sa.column("signature_key", sa.String(length=64)),
        sa.column("occurred_at", sa.DateTime(timezone=True)),
    )

    rows = bind.execute(
        sa.select(
            platform_runtime_events.c.id,
            platform_runtime_events.c.signature_key,
            platform_runtime_events.c.occurred_at,
        ).order_by(platform_runtime_events.c.occurred_at.asc(), platform_runtime_events.c.id.asc())
    ).mappings()

    latest_by_signature: dict[str, dict[str, object]] = {}
    duplicate_ids: list[int] = []
    for row in rows:
        signature_key = str(row["signature_key"])
        current = latest_by_signature.get(signature_key)
        if current is None or (row["occurred_at"], row["id"]) > (current["occurred_at"], current["id"]):
            if current is not None:
                duplicate_ids.append(int(current["id"]))
            latest_by_signature[signature_key] = dict(row)
            continue
        duplicate_ids.append(int(row["id"]))

    if duplicate_ids:
        bind.execute(
            platform_runtime_events.delete().where(platform_runtime_events.c.id.in_(sorted(set(duplicate_ids))))
        )


def upgrade() -> None:
    with op.batch_alter_table("platform_runtime_events") as batch_op:
        batch_op.drop_constraint("uq_platform_runtime_events_signature_key", type_="unique")
        batch_op.create_index("ix_platform_runtime_events_signature_key", ["signature_key"], unique=False)

    op.create_table(
        "platform_runtime_event_states",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=True),
        sa.Column("stream_session_id", sa.Integer(), nullable=True),
        sa.Column("latest_event_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("source_kind", sa.Enum("platform", name="platform_runtime_event_source", native_enum=False), nullable=False),
        sa.Column(
            "severity",
            sa.Enum("info", "warning", "critical", name="realtime_event_severity", native_enum=False),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("signature_key", sa.String(length=64), nullable=False),
        sa.Column("focus_recommended", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("focus_reason", sa.String(length=255), nullable=True),
        sa.Column("first_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint(
            "stream_session_id IS NULL OR camera_id IS NOT NULL",
            name="platform_runtime_event_states_stream_session_requires_camera",
        ),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["camera_id", "stream_session_id"],
            ["stream_sessions.camera_id", "stream_sessions.id"],
            name="fk_platform_runtime_event_states_camera_stream_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["latest_event_id"], ["platform_runtime_events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("signature_key", name="uq_platform_runtime_event_states_signature_key"),
    )
    op.create_index(
        "ix_platform_runtime_event_states_camera_id",
        "platform_runtime_event_states",
        ["camera_id"],
    )
    op.create_index(
        "ix_platform_runtime_event_states_stream_session_id",
        "platform_runtime_event_states",
        ["stream_session_id"],
    )
    op.create_index(
        "ix_platform_runtime_event_states_event_type",
        "platform_runtime_event_states",
        ["event_type"],
    )
    op.create_index(
        "ix_platform_runtime_event_states_first_occurred_at",
        "platform_runtime_event_states",
        ["first_occurred_at"],
    )
    op.create_index(
        "ix_platform_runtime_event_states_last_observed_at",
        "platform_runtime_event_states",
        ["last_observed_at"],
    )

    _backfill_platform_runtime_event_states()


def downgrade() -> None:
    op.drop_index("ix_platform_runtime_event_states_last_observed_at", table_name="platform_runtime_event_states")
    op.drop_index("ix_platform_runtime_event_states_first_occurred_at", table_name="platform_runtime_event_states")
    op.drop_index("ix_platform_runtime_event_states_event_type", table_name="platform_runtime_event_states")
    op.drop_index("ix_platform_runtime_event_states_stream_session_id", table_name="platform_runtime_event_states")
    op.drop_index("ix_platform_runtime_event_states_camera_id", table_name="platform_runtime_event_states")
    op.drop_table("platform_runtime_event_states")

    _dedupe_platform_runtime_events_for_downgrade()

    with op.batch_alter_table("platform_runtime_events") as batch_op:
        batch_op.drop_index("ix_platform_runtime_events_signature_key")
        batch_op.create_unique_constraint("uq_platform_runtime_events_signature_key", ["signature_key"])
