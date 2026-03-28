from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base


class SystemInfo(Base):
    """Bootstrap metadata row for the Phase 1 database scaffold.

    Task 3 keeps ``id=1`` by spec, so normal ORM usage is intentionally
    singleton-style rather than a multi-row allocation pattern.
    """

    __tablename__ = "system_info"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    app_name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    phase_label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


__all__ = ["SystemInfo"]
