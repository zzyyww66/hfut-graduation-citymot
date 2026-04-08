import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from apps.api.db.models import RealtimeOperatorPreference, ResultIngestBatch, User
from apps.api.realtime.event_hub import (
    REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE,
    get_realtime_event_hub,
    reset_realtime_event_hub,
)
from apps.api.routes import realtime as realtime_routes
from apps.api.realtime import service as realtime_service
from apps.api.results import service as results_service
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from tests.system.test_auth_api import bearer_headers
from tests.system.test_realtime_api import build_operator_client
from tests.system.test_results_api import EDGE_HEADERS, build_ingest_payload


@pytest.fixture(autouse=True)
def reset_runtime_manager() -> None:
    reset_ingestion_runtime_manager()
    yield
    reset_ingestion_runtime_manager()


@pytest.fixture(autouse=True)
def restore_session_local_bind() -> None:
    original_bind = SessionLocal.kw.get("bind")
    yield
    SessionLocal.configure(bind=original_bind)


@pytest.fixture(autouse=True)
def reset_event_hub() -> None:
    reset_realtime_event_hub()
    yield
    reset_realtime_event_hub()


def _get_ws_ticket(client, headers: dict[str, str]) -> str:
    response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert response.status_code == 200
    ticket = response.json()["ws_ticket"]
    assert isinstance(ticket, str) and ticket
    return ticket


def _receive_json_with_timeout(
    websocket,
    *,
    timeout: float = 2.0,
    fail_on_timeout: bool = True,
) -> dict[str, object] | None:
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(websocket.receive_json)
    try:
        message = future.result(timeout=timeout)
    except FutureTimeoutError:
        future.cancel()
        executor.shutdown(wait=False, cancel_futures=True)
        if fail_on_timeout:
            pytest.fail(f"Timed out waiting for websocket message after {timeout} seconds")
        return None
    executor.shutdown(wait=False, cancel_futures=True)
    assert isinstance(message, dict)
    return message


def test_realtime_focus_patch_emits_focus_updated_websocket_message(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    ticket = _get_ws_ticket(client, headers)
    target_camera_id = camera_ids[-1]

    with client.websocket_connect(f"/api/v1/realtime/ws?ticket={ticket}") as websocket:
        response = client.patch(
            "/api/v1/realtime/focus",
            headers=headers,
            json={
                "mode": "manual_locked",
                "camera_id": target_camera_id,
                "auto_follow_enabled": False,
            },
        )

        assert response.status_code == 200
        messages = [_receive_json_with_timeout(websocket) for _ in range(2)]

    focus_message = next(message for message in messages if message["type"] == "focus.updated")
    assert focus_message["focus"]["mode"] == "manual_locked"
    assert focus_message["focus"]["camera_id"] == target_camera_id
    assert focus_message["focus"]["auto_follow_enabled"] is False


def test_realtime_focus_patch_requests_dashboard_snapshot_refresh_for_connected_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    ticket = _get_ws_ticket(client, headers)
    target_camera_id = camera_ids[-1]

    with client.websocket_connect(f"/api/v1/realtime/ws?ticket={ticket}") as websocket:
        response = client.patch(
            "/api/v1/realtime/focus",
            headers=headers,
            json={
                "mode": "manual_locked",
                "camera_id": target_camera_id,
                "auto_follow_enabled": False,
            },
        )

        assert response.status_code == 200
        observed_types = {_receive_json_with_timeout(websocket)["type"] for _ in range(2)}

    assert "focus.updated" in observed_types
    assert "dashboard.snapshot.refreshed" in observed_types


def test_result_ingest_emits_event_created_and_overlay_updated_websocket_messages(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    ticket = _get_ws_ticket(client, headers)
    payload = build_ingest_payload(camera_id, stream_session_id)
    payload["frames"][0]["events"] = [
        {
            "event_type": "intrusion_detected",
            "severity": "critical",
            "title": "Intrusion detected",
            "detail": "Restricted zone entry detected",
            "focus_recommended": True,
            "focus_reason": "result:intrusion_detected",
        }
    ]

    with client.websocket_connect(f"/api/v1/realtime/ws?ticket={ticket}") as websocket:
        response = client.post(
            "/api/v1/results/ingest/batches",
            headers=EDGE_HEADERS,
            json=payload,
        )

        assert response.status_code == 202
        messages = [_receive_json_with_timeout(websocket) for _ in range(5)]

    first_message = next(message for message in messages if message["type"] == "event.created")
    second_message = next(message for message in messages if message["type"] == "overlay.updated")

    assert first_message["event"]["camera_id"] == camera_id
    assert first_message["event"]["event_type"] == "intrusion_detected"
    assert first_message["event"]["severity"] == "critical"

    assert second_message["camera_id"] == camera_id
    assert second_message["result_version_slug"] == "realtime"


def test_result_ingest_requests_dashboard_snapshot_refresh_for_connected_realtime_clients(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    ticket = _get_ws_ticket(client, headers)
    payload = build_ingest_payload(camera_id, stream_session_id)
    payload["frames"][0]["events"] = [
        {
            "event_type": "intrusion_detected",
            "severity": "critical",
            "title": "Intrusion detected",
            "detail": "Realtime subscribers should be told to refresh the dashboard snapshot.",
            "focus_recommended": True,
            "focus_reason": "result:intrusion_detected",
        }
    ]

    with client.websocket_connect(f"/api/v1/realtime/ws?ticket={ticket}") as websocket:
        response = client.post(
            "/api/v1/results/ingest/batches",
            headers=EDGE_HEADERS,
            json=payload,
        )

        assert response.status_code == 202
        observed_types: set[str] = set()
        expected_types = {
            "dashboard.snapshot.refreshed",
            "event.created",
            "overlay.updated",
        }
        for _ in range(5):
            observed_types.add(_receive_json_with_timeout(websocket)["type"])
            if expected_types <= observed_types:
                break

    assert "dashboard.snapshot.refreshed" in observed_types
    assert "event.created" in observed_types
    assert "overlay.updated" in observed_types


def test_runtime_only_device_stop_emits_dashboard_refresh_and_channel_update_websocket_messages(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    ticket = _get_ws_ticket(client, headers)
    target_camera_id = camera_ids[-1]
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@citymot.io", "password": "super-secret-pass"},
    )
    assert admin_login.status_code == 200
    admin_headers = bearer_headers(str(admin_login.json()["access_token"]))

    with client.websocket_connect(f"/api/v1/realtime/ws?ticket={ticket}") as websocket:
        response = client.post(
            f"/api/v1/devices/cameras/{target_camera_id}/stop",
            headers=admin_headers,
        )

        assert response.status_code == 200
        observed_types: set[str] = set()
        updated_camera_ids: set[int] = set()
        expected_types = {
            "dashboard.snapshot.refreshed",
            "channel.updated",
        }
        for _ in range(5):
            message = _receive_json_with_timeout(websocket, timeout=1.0, fail_on_timeout=False)
            if message is None:
                break
            observed_types.add(str(message["type"]))
            if message["type"] == "channel.updated":
                updated_camera_ids.add(int(message["channel"]["camera_id"]))
            if expected_types <= observed_types and target_camera_id in updated_camera_ids:
                break

    assert expected_types <= observed_types
    assert target_camera_id in updated_camera_ids


def test_realtime_websocket_rejects_invalid_ticket(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/realtime/ws?ticket=invalid-ticket"):
            pass


def test_realtime_event_hub_bounds_subscription_backlog_and_drops_oldest_messages() -> None:
    async def run_scenario() -> None:
        hub = get_realtime_event_hub()
        subscription = hub.subscribe(user_id=99)
        queue_size = REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE
        overflow = 5

        assert queue_size == 128

        try:
            for sequence in range(queue_size + overflow):
                hub.publish({"type": "event.created", "sequence": sequence}, user_id=99)

            assert len(subscription._buffer) == queue_size
            assert subscription.dropped_message_count == overflow
            messages = [await subscription.get() for _ in range(queue_size)]
        finally:
            hub.unsubscribe(subscription)

        assert [message["sequence"] for message in messages] == list(range(overflow, overflow + queue_size))

    asyncio.run(run_scenario())


def test_realtime_event_hub_is_immediately_bounded_even_when_subscriber_loop_is_not_running() -> None:
    hub = get_realtime_event_hub()
    loop = asyncio.new_event_loop()
    subscription = hub.subscribe(user_id=101, loop=loop)
    queue_size = REALTIME_EVENT_SUBSCRIPTION_QUEUE_SIZE
    overflow = 5

    assert queue_size == 128

    try:
        for sequence in range(queue_size + overflow):
            hub.publish({"type": "event.created", "sequence": sequence}, user_id=101)

        assert len(subscription._buffer) == queue_size
        assert subscription.dropped_message_count == overflow
        assert [message["sequence"] for message in subscription._buffer] == list(
            range(overflow, overflow + queue_size)
        )
    finally:
        hub.unsubscribe(subscription)
        loop.close()


def test_focus_publish_failure_does_not_break_patch_or_persistence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    target_camera_id = camera_ids[-1]

    def fail_publish(*, user_id: int, focus) -> None:
        raise RuntimeError(f"focus publish failed for user {user_id}")

    monkeypatch.setattr(realtime_service, "publish_focus_updated", fail_publish)

    response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={
            "mode": "manual_locked",
            "camera_id": target_camera_id,
            "auto_follow_enabled": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["camera_id"] == target_camera_id

    with SessionLocal() as session:
        user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        assert user_id is not None
        preference = session.get(RealtimeOperatorPreference, user_id)

    assert preference is not None
    assert preference.locked_camera_id == target_camera_id
    assert preference.focus_mode == "manual_locked"
    assert preference.auto_follow_enabled is False


def test_result_publish_failure_does_not_break_accepted_ingest_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    payload = build_ingest_payload(camera_id, stream_session_id)

    def fail_publish(events) -> None:
        raise RuntimeError(f"result publish failed for {len(events)} events")

    monkeypatch.setattr(results_service, "publish_result_events", fail_publish)

    response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=payload,
    )

    assert response.status_code == 202
    assert response.json()["status"] == "accepted"

    with SessionLocal() as session:
        batch = session.scalar(
            select(ResultIngestBatch).where(
                ResultIngestBatch.camera_id == camera_id,
                ResultIngestBatch.stream_session_id == stream_session_id,
                ResultIngestBatch.batch_sequence == payload["batch_sequence"],
            )
        )

    assert batch is not None
    assert batch.status == "accepted"
    assert batch.failed_delivery_count == 0
    assert batch.last_error_detail is None


def test_realtime_websocket_accept_failure_does_not_leak_subscription(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    ticket = _get_ws_ticket(client, headers)
    hub = get_realtime_event_hub()

    class FailingAcceptWebSocket:
        async def accept(self) -> None:
            raise RuntimeError("accept failed")

        async def close(self, *, code: int = 1000, reason: str | None = None) -> None:
            return None

        async def receive(self):
            raise AssertionError("receive should not be called when accept fails")

        async def send_json(self, message) -> None:
            raise AssertionError("send_json should not be called when accept fails")

    with pytest.raises(RuntimeError, match="accept failed"):
        asyncio.run(realtime_routes.realtime_websocket(FailingAcceptWebSocket(), ticket=ticket))

    assert hub._subscriptions == {}
