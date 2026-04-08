from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, get_args

RealtimePublicationPolicy = Literal["full_grid", "bounded_grid", "focus_only"]
PublicationPolicy = RealtimePublicationPolicy
REALTIME_PUBLICATION_POLICIES = get_args(RealtimePublicationPolicy)

RealtimeMediaStatus = Literal["ready", "standby", "degraded", "unavailable"]
REALTIME_MEDIA_STATUSES = get_args(RealtimeMediaStatus)


def resolve_published_camera_ids(
    *,
    ordered_camera_ids: Sequence[int],
    focus_camera_id: int | None,
    publication_policy: RealtimePublicationPolicy,
    eager_secondary_limit: int,
) -> set[int]:
    if publication_policy == "full_grid":
        return set(ordered_camera_ids)

    if focus_camera_id is None:
        return {ordered_camera_ids[0]} if ordered_camera_ids else set()

    if publication_policy == "focus_only":
        return {focus_camera_id}

    ordered_secondary_camera_ids = [
        camera_id for camera_id in ordered_camera_ids if camera_id != focus_camera_id
    ]
    return {
        focus_camera_id,
        *ordered_secondary_camera_ids[: max(eager_secondary_limit, 0)],
    }


__all__ = [
    "PublicationPolicy",
    "REALTIME_MEDIA_STATUSES",
    "REALTIME_PUBLICATION_POLICIES",
    "RealtimeMediaStatus",
    "RealtimePublicationPolicy",
    "resolve_published_camera_ids",
]
