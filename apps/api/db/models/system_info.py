from datetime import datetime

from sqlalchemy import DateTime, Integer, String, event, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from apps.api.db.base import Base


class SystemInfo(Base):
    __tablename__ = "system_info"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    app_name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    phase_label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


@event.listens_for(Session, "before_flush")
def assign_pending_system_info_ids(session: Session, flush_context: object, instances: object | None) -> None:
    pending_rows = [row for row in session.new if isinstance(row, SystemInfo) and row.id is None]
    if not pending_rows:
        return

    existing_max = session.execute(select(func.max(SystemInfo.id))).scalar_one_or_none() or 0
    reserved_ids = [row.id for row in session.new if isinstance(row, SystemInfo) and row.id is not None]
    next_id = max([existing_max, *reserved_ids], default=0) + 1

    for row in pending_rows:
        row.id = next_id
        next_id += 1


__all__ = ["SystemInfo"]
