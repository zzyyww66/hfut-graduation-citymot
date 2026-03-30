from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field

from apps.api.realtime.schemas import RealtimeEventRead, RealtimeFocusStateRead

RealtimeHubMessage = dict[str, object]
_QUEUE_CLOSE_SENTINEL = object()


@dataclass(eq=False, slots=True)
class RealtimeEventSubscription:
    user_id: int
    _messages: queue.Queue[RealtimeHubMessage | object] = field(default_factory=queue.Queue)
    _closed: bool = False

    def publish(self, message: RealtimeHubMessage) -> None:
        if self._closed:
            return
        self._messages.put(message)

    def get(self) -> RealtimeHubMessage | None:
        message = self._messages.get()
        if message is _QUEUE_CLOSE_SENTINEL:
            return None
        return message

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._messages.put(_QUEUE_CLOSE_SENTINEL)


class RealtimeEventHub:
    def __init__(self) -> None:
        self._subscriptions: dict[int, list[RealtimeEventSubscription]] = {}
        self._lock = threading.Lock()

    def subscribe(self, user_id: int) -> RealtimeEventSubscription:
        subscription = RealtimeEventSubscription(user_id=user_id)
        with self._lock:
            self._subscriptions.setdefault(user_id, []).append(subscription)
        return subscription

    def unsubscribe(self, subscription: RealtimeEventSubscription) -> None:
        subscription.close()
        with self._lock:
            subscribers = self._subscriptions.get(subscription.user_id)
            if subscribers is None:
                return
            self._subscriptions[subscription.user_id] = [
                existing for existing in subscribers if existing is not subscription
            ]
            if not self._subscriptions[subscription.user_id]:
                del self._subscriptions[subscription.user_id]

    def publish(self, message: RealtimeHubMessage, *, user_id: int | None = None) -> None:
        with self._lock:
            if user_id is None:
                subscribers = [
                    subscription
                    for subscriptions in self._subscriptions.values()
                    for subscription in subscriptions
                ]
            else:
                subscribers = list(self._subscriptions.get(user_id, []))

        for subscription in subscribers:
            subscription.publish(message)

    def reset(self) -> None:
        with self._lock:
            subscriptions = [
                subscription
                for per_user_subscriptions in self._subscriptions.values()
                for subscription in per_user_subscriptions
            ]
            self._subscriptions.clear()

        for subscription in subscriptions:
            subscription.close()


_event_hub = RealtimeEventHub()


def get_realtime_event_hub() -> RealtimeEventHub:
    return _event_hub


def reset_realtime_event_hub() -> None:
    _event_hub.reset()


def focus_updated_message(focus: RealtimeFocusStateRead) -> RealtimeHubMessage:
    return {"type": "focus.updated", "focus": focus.model_dump(mode="json")}


def event_created_message(event: RealtimeEventRead) -> RealtimeHubMessage:
    return {"type": "event.created", "event": event.model_dump(mode="json")}


def overlay_updated_message(
    *,
    camera_id: int,
    result_version_id: int | None,
    result_version_slug: str | None,
) -> RealtimeHubMessage:
    return {
        "type": "overlay.updated",
        "camera_id": camera_id,
        "result_version_id": result_version_id,
        "result_version_slug": result_version_slug,
    }


def publish_focus_updated(*, user_id: int, focus: RealtimeFocusStateRead) -> None:
    get_realtime_event_hub().publish(focus_updated_message(focus), user_id=user_id)


def publish_result_events(events: list[RealtimeEventRead]) -> None:
    hub = get_realtime_event_hub()
    for event in events:
        hub.publish(event_created_message(event))


def publish_overlay_updated(
    *,
    camera_id: int,
    result_version_id: int | None,
    result_version_slug: str | None,
) -> None:
    get_realtime_event_hub().publish(
        overlay_updated_message(
            camera_id=camera_id,
            result_version_id=result_version_id,
            result_version_slug=result_version_slug,
        )
    )


__all__ = [
    "RealtimeEventHub",
    "RealtimeEventSubscription",
    "RealtimeHubMessage",
    "event_created_message",
    "focus_updated_message",
    "get_realtime_event_hub",
    "overlay_updated_message",
    "publish_focus_updated",
    "publish_overlay_updated",
    "publish_result_events",
    "reset_realtime_event_hub",
]
