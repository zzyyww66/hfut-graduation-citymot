from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

from apps.api.realtime.event_hub import get_realtime_event_hub, reset_realtime_event_hub
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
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


def _receive_json_with_timeout(websocket, *, timeout: float = 2.0) -> dict[str, object]:
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(websocket.receive_json)
        try:
            message = future.result(timeout=timeout)
        except FutureTimeoutError as error:
            pytest.fail(f"Timed out waiting for websocket message after {timeout} seconds")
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
        message = _receive_json_with_timeout(websocket)

    assert message["type"] == "focus.updated"
    assert message["focus"]["mode"] == "manual_locked"
    assert message["focus"]["camera_id"] == target_camera_id
    assert message["focus"]["auto_follow_enabled"] is False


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
        first_message = _receive_json_with_timeout(websocket)
        second_message = _receive_json_with_timeout(websocket)

    assert first_message["type"] == "event.created"
    assert first_message["event"]["camera_id"] == camera_id
    assert first_message["event"]["event_type"] == "intrusion_detected"
    assert first_message["event"]["severity"] == "critical"

    assert second_message["type"] == "overlay.updated"
    assert second_message["camera_id"] == camera_id
    assert second_message["result_version_slug"] == "realtime"


def test_realtime_websocket_rejects_invalid_ticket(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/realtime/ws?ticket=invalid-ticket"):
            pass


def test_realtime_event_hub_bounds_subscription_backlog_and_drops_oldest_messages() -> None:
    hub = get_realtime_event_hub()
    subscription = hub.subscribe(user_id=99)
    queue_size = 32
    overflow = 5

    try:
        for sequence in range(queue_size + overflow):
            hub.publish({"type": "event.created", "sequence": sequence}, user_id=99)

        assert subscription._messages.qsize() == queue_size

        messages = [
            subscription._messages.get_nowait()
            for _ in range(queue_size)
        ]
    finally:
        hub.unsubscribe(subscription)

    assert [message["sequence"] for message in messages] == list(range(overflow, overflow + queue_size))
