from __future__ import annotations

from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True, slots=True)
class ProjectionRevision:
    revision: int
    dropped_message_count: int = 0


class _RealtimeProjectionRevisionStore:
    def __init__(self) -> None:
        self._revision = 0
        self._lock = Lock()

    def current(self, *, dropped_message_count: int = 0) -> ProjectionRevision:
        with self._lock:
            revision = self._revision
        return ProjectionRevision(
            revision=revision,
            dropped_message_count=max(dropped_message_count, 0),
        )

    def advance(self) -> ProjectionRevision:
        with self._lock:
            self._revision += 1
            revision = self._revision
        return ProjectionRevision(revision=revision, dropped_message_count=0)

    def reset(self) -> None:
        with self._lock:
            self._revision = 0


_projection_revision_store = _RealtimeProjectionRevisionStore()


def read_realtime_projection_revision(
    *,
    dropped_message_count: int = 0,
) -> ProjectionRevision:
    return _projection_revision_store.current(
        dropped_message_count=dropped_message_count,
    )


def advance_realtime_projection_revision() -> ProjectionRevision:
    return _projection_revision_store.advance()


def reset_realtime_projection_revision() -> None:
    _projection_revision_store.reset()


__all__ = [
    "ProjectionRevision",
    "advance_realtime_projection_revision",
    "read_realtime_projection_revision",
    "reset_realtime_projection_revision",
]
