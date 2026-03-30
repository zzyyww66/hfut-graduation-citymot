from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.api.db.models import (
    Camera,
    EdgeNode,
    PlatformRuntimeEvent,
    RecordingSegment,
    RealtimeOperatorPreference,
    StreamSession,
    User,
)
from apps.api.db.session import SessionLocal
from apps.api.devices.runtime import reset_ingestion_runtime_manager
from tests.system.test_auth_api import bearer_headers, seed_canonical_role_user
from tests.system.test_recordings_api import build_admin_client
from tests.system.test_results_api import EDGE_HEADERS, build_ingest_payload, seed_result_targets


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


def build_operator_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[TestClient, dict[str, str], int, int, list[int]]:
    monkeypatch.setenv("CITYMOT_EDGE_INGEST_TOKEN", "phase5-edge-token")
    client, _admin_headers = build_admin_client(monkeypatch, tmp_path)
    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator@citymot.io",
            password="operator-pass",
            display_name="Monitoring Operator",
        )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "operator@citymot.io", "password": "operator-pass"},
    )
    assert login_response.status_code == 200
    headers = bearer_headers(str(login_response.json()["access_token"]))

    camera_id, stream_session_id = seed_result_targets()
    additional_camera_ids = seed_additional_realtime_channels()
    return client, headers, camera_id, stream_session_id, [camera_id, *additional_camera_ids]


def seed_additional_realtime_channels() -> list[int]:
    base = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)

    with SessionLocal() as session:
        edge_node = session.scalar(select(EdgeNode).where(EdgeNode.slug == "api-node"))
        if edge_node is None:
            edge_node = EdgeNode(slug="api-node", name="API Node", node_type="simulated_edge")
            session.add(edge_node)
            session.flush()

        camera_ids: list[int] = []
        for index in (2, 3):
            slug = f"demo-{index:02d}"
            camera = Camera(
                slug=slug,
                name=f"Demo Camera {index:02d}",
                edge_node_id=edge_node.id,
                source_type="simulated_edge",
                source_uri=f"videos/{slug}.mp4",
                status="running",
            )
            session.add(camera)
            session.flush()

            stream_session = StreamSession(
                camera_id=camera.id,
                status="running",
                health_state="healthy",
                reconnect_attempts=0,
                reconnect_backoff_seconds=5,
                normalized_source={
                    "source_type": "simulated_edge",
                    "resolved_uri": f"videos/{slug}.mp4",
                    "health_state": "healthy",
                    "last_error": None,
                },
                started_at=base,
                last_heartbeat_at=base + timedelta(seconds=5),
            )
            session.add(stream_session)
            session.flush()

            session.add(
                RecordingSegment(
                    camera_id=camera.id,
                    stream_session_id=stream_session.id,
                    segment_index=0,
                    start_timestamp=base,
                    end_timestamp=base + timedelta(seconds=30),
                    local_path=f"runtime/recordings/{slug}/segment-000000",
                    container="jpeg_sequence",
                    codec="jpeg",
                    fps=25.0,
                    frame_count=750,
                    duration_seconds=30.0,
                    status="finalized",
                    integrity_flag="ok",
                )
            )
            camera_ids.append(camera.id)

        session.commit()
        return camera_ids


def insert_platform_runtime_event(camera_id: int, stream_session_id: int) -> None:
    with SessionLocal() as session:
        session.add(
            PlatformRuntimeEvent(
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                event_type="recorder_stale",
                source_kind="platform",
                severity="warning",
                title="Recorder is stale",
                detail="No finalized recording segment landed in the last interval",
                focus_recommended=True,
                focus_reason="recorder_stale",
                occurred_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
            )
        )
        session.commit()


def test_realtime_dashboard_snapshot_includes_unified_events_focus_media_and_handoffs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    payload = build_ingest_payload(camera_id, stream_session_id)
    payload["frames"][0]["events"] = [
        {
            "event_type": "alignment_warning",
            "severity": "warning",
            "title": "Alignment warning",
            "detail": "Frame arrived slightly outside the recording window",
            "focus_recommended": True,
            "focus_reason": "result_alignment_warning",
        }
    ]
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=payload,
    )
    assert ingest_response.status_code == 202
    insert_platform_runtime_event(camera_id, stream_session_id)

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["focus"]["mode"] == "auto_follow"
    assert body["focus"]["camera_id"] == camera_id
    assert sum(1 for item in body["channels"] if item["focused"]) == 1
    assert sorted(item["camera_id"] for item in body["channels"]) == sorted(camera_ids)

    focused_channel = next(item for item in body["channels"] if item["focused"])
    assert focused_channel["camera_id"] == camera_id
    assert focused_channel["history_handoff_url"].startswith("/history?")

    assert {item["source_kind"] for item in body["events"]} >= {"result", "platform"}
    assert sum(1 for item in body["media"] if item["profile"] == "primary") == 1
    assert sum(1 for item in body["media"] if item["profile"] == "tile") == len(body["channels"]) - 1
    assert {item["camera_id"] for item in body["media"]} == set(camera_ids)
    assert isinstance(body["ws_ticket"], str) and body["ws_ticket"]


def test_realtime_focus_patch_persists_operator_preference(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert ingest_response.status_code == 202

    response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "manual_with_auto_follow", "camera_id": camera_id, "auto_follow_enabled": True},
    )

    assert response.status_code == 200
    assert response.json()["mode"] == "manual_with_auto_follow"
    assert response.json()["camera_id"] == camera_id
    assert response.json()["locked_camera_id"] == camera_id
    assert response.json()["return_camera_id"] == camera_id
    assert response.json()["auto_follow_enabled"] is True

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert preference is not None
    assert preference.focus_mode == "manual_with_auto_follow"
    assert preference.locked_camera_id == camera_id
    assert preference.last_manual_camera_id == camera_id
    assert preference.auto_follow_enabled is True


def test_realtime_overlay_proxy_uses_phase_five_result_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    ingest_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_ingest_payload(camera_id, stream_session_id),
    )
    assert ingest_response.status_code == 202

    window_end = datetime(2026, 3, 30, 8, 30, tzinfo=UTC)
    window_start = window_end - timedelta(seconds=10)

    response = client.get(
        f"/api/v1/realtime/cameras/{camera_id}/overlay",
        headers=headers,
        params={"start": window_start.isoformat(), "end": window_end.isoformat()},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["camera_id"] == camera_id
    assert body["result_version_slug"] == "realtime"
    assert isinstance(body["frames"], list)
