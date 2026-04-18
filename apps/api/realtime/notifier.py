from __future__ import annotations

import logging

from apps.api.db.session import SessionLocal
from apps.api.realtime.event_hub import (
    get_realtime_event_hub,
    publish_channel_updated,
    publish_dashboard_snapshot_refreshed,
    publish_media_status_changed,
)
from apps.api.realtime.event_state_reconciler import get_event_state_reconciler
from apps.api.realtime.projection_revision import advance_realtime_projection_revision

LOGGER = logging.getLogger(__name__)


def publish_realtime_dashboard_refreshes(camera_id: int) -> None:
    """Push websocket increments for subscribed users after a dashboard-visible camera change."""

    advance_realtime_projection_revision()
    # Ask the reconciler to flush ``PlatformRuntimeEventState`` so the next
    # snapshot (either here or the follow-up REST GET) sees stable event ids
    # instead of ``platform-pending-*`` placeholders.
    get_event_state_reconciler().request()
    user_ids = get_realtime_event_hub().subscribed_user_ids()
    if not user_ids:
        return

    from apps.api.realtime.service import build_dashboard_snapshot

    for user_id in user_ids:
        try:
            with SessionLocal() as session:
                snapshot = build_dashboard_snapshot(session, user_id)
                publish_dashboard_snapshot_refreshed(user_id=user_id, snapshot=snapshot)

                channel = next(
                    (item for item in snapshot.channels if item.camera_id == camera_id),
                    None,
                )
                if channel is not None:
                    publish_channel_updated(user_id=user_id, channel=channel)

                media = next(
                    (item for item in snapshot.media if item.camera_id == camera_id),
                    None,
                )
                if media is not None:
                    publish_media_status_changed(user_id=user_id, media=media)
        except Exception:
            LOGGER.exception(
                "Failed to publish realtime dashboard refresh for camera %s user %s",
                camera_id,
                user_id,
            )


__all__ = ["publish_realtime_dashboard_refreshes"]
