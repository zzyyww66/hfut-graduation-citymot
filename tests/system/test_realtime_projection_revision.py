import asyncio
from pathlib import Path

import pytest

from apps.api.realtime.event_hub import (
    REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE,
    get_realtime_event_hub,
    reset_realtime_event_hub,
)
from tests.system.test_realtime_api import build_operator_client


@pytest.fixture(autouse=True)
def reset_event_hub() -> None:
    reset_realtime_event_hub()
    yield
    reset_realtime_event_hub()


def test_realtime_dashboard_exposes_projection_revision_and_drop_counter(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(
        monkeypatch,
        tmp_path,
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["projection_revision"] >= 0
    assert body["dropped_message_count"] == 0


def test_realtime_dashboard_projection_revision_advances_after_focus_change(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(
        monkeypatch,
        tmp_path,
    )

    initial_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert initial_response.status_code == 200
    initial_revision = initial_response.json()["projection_revision"]

    update_response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={
            "mode": "manual_locked",
            "camera_id": camera_ids[-1],
            "auto_follow_enabled": False,
        },
    )
    assert update_response.status_code == 200

    updated_response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert updated_response.status_code == 200
    assert updated_response.json()["projection_revision"] > initial_revision


def test_realtime_event_hub_tracks_dropped_messages_per_subscription() -> None:
    async def run_scenario() -> None:
        hub = get_realtime_event_hub()
        subscription = hub.subscribe(user_id=77)
        overflow = 5

        assert REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE == 128

        try:
            for sequence in range(REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE + overflow):
                hub.publish({"type": "event.created", "sequence": sequence}, user_id=77)

            assert len(subscription._buffer) == REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE
            assert subscription.dropped_message_count == overflow

            messages = [
                await subscription.get()
                for _ in range(REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE)
            ]
        finally:
            hub.unsubscribe(subscription)

        assert [message["sequence"] for message in messages] == list(
            range(overflow, overflow + REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE)
        )

    asyncio.run(run_scenario())
