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


def lookup_active_stream_session_id(camera_id: int) -> int:
    with SessionLocal() as session:
        stream_session_id = session.scalar(
            select(StreamSession.id).where(
                StreamSession.camera_id == camera_id,
                StreamSession.stopped_at.is_(None),
            )
        )
    assert stream_session_id is not None
    return int(stream_session_id)


def build_camera_ingest_payload(
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
    frame_timestamp_ms: int,
    batch_sequence: int,
    event_type: str = "alignment_warning",
    title: str = "Alignment warning",
    detail: str = "Frame arrived slightly outside the recording window",
) -> dict[str, object]:
    payload = build_ingest_payload(
        camera_id,
        stream_session_id,
        batch_sequence=batch_sequence,
    )
    payload["camera_slug"] = camera_slug
    payload["frames"][0]["frame_timestamp_ms"] = frame_timestamp_ms
    payload["frames"][0]["events"] = [
        {
            "event_type": event_type,
            "severity": "warning",
            "title": title,
            "detail": detail,
            "focus_recommended": True,
            "focus_reason": f"result:{event_type}",
        }
    ]
    return payload


def build_empty_camera_ingest_payload(
    *,
    camera_id: int,
    camera_slug: str,
    stream_session_id: int,
    frame_timestamp_ms: int,
    batch_sequence: int,
) -> dict[str, object]:
    payload = build_ingest_payload(
        camera_id,
        stream_session_id,
        batch_sequence=batch_sequence,
    )
    payload["camera_slug"] = camera_slug
    payload["frames"][0]["frame_timestamp_ms"] = frame_timestamp_ms
    payload["frames"][0]["events"] = []
    return payload


def insert_platform_runtime_event(
    *,
    camera_id: int | None,
    stream_session_id: int | None,
    event_type: str = "recorder_stale",
    severity: str = "warning",
    title: str = "Recorder is stale",
    detail: str = "No finalized recording segment landed in the last interval",
    focus_recommended: bool = True,
    focus_reason: str | None = "recorder_stale",
    occurred_at: datetime | None = None,
) -> None:
    with SessionLocal() as session:
        session.add(
            PlatformRuntimeEvent(
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                event_type=event_type,
                source_kind="platform",
                severity=severity,
                title=title,
                detail=detail,
                focus_recommended=focus_recommended,
                focus_reason=focus_reason,
                occurred_at=occurred_at or datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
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
    insert_platform_runtime_event(camera_id=camera_id, stream_session_id=stream_session_id)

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


def test_realtime_dashboard_snapshot_keeps_sparse_recent_result_event_after_many_newer_empty_frames(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=camera_id,
            camera_slug="demo-01",
            stream_session_id=stream_session_id,
            frame_timestamp_ms=1000,
            batch_sequence=1,
            event_type="alignment_warning",
            title="Alignment warning",
            detail="Sparse warning event that should survive later empty frames",
        ),
    )
    assert event_response.status_code == 202

    for batch_sequence in range(2, 108):
        empty_response = client.post(
            "/api/v1/results/ingest/batches",
            headers=EDGE_HEADERS,
            json=build_empty_camera_ingest_payload(
                camera_id=camera_id,
                camera_slug="demo-01",
                stream_session_id=stream_session_id,
                frame_timestamp_ms=1000 + (batch_sequence * 40),
                batch_sequence=batch_sequence,
            ),
        )
        assert empty_response.status_code == 202

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    result_event = next(
        event
        for event in body["events"]
        if event["source_kind"] == "result" and event["detail"] == "Sparse warning event that should survive later empty frames"
    )
    assert result_event["camera_id"] == camera_id


def test_realtime_dashboard_snapshot_prefers_higher_priority_event_over_newer_warning(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    warning_camera_id = camera_ids[1]
    critical_camera_id = camera_ids[2]
    warning_session_id = lookup_active_stream_session_id(warning_camera_id)
    critical_session_id = lookup_active_stream_session_id(critical_camera_id)

    insert_platform_runtime_event(
        camera_id=warning_camera_id,
        stream_session_id=warning_session_id,
        event_type="alignment_warning",
        severity="warning",
        title="Fresh warning",
        detail="A newer warning landed on camera 2",
        focus_reason="platform:warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 6, tzinfo=UTC),
    )
    insert_platform_runtime_event(
        camera_id=critical_camera_id,
        stream_session_id=critical_session_id,
        event_type="stream_failure",
        severity="critical",
        title="Slightly older critical event",
        detail="A critical failure landed slightly earlier on camera 3",
        focus_reason="platform:critical",
        occurred_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["focus"]["camera_id"] == critical_camera_id


def test_realtime_dashboard_snapshot_penalizes_degraded_channel_when_equal_priority_events_compete(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    healthy_camera_id = camera_ids[1]
    degraded_camera_id = camera_ids[2]
    healthy_session_id = lookup_active_stream_session_id(healthy_camera_id)
    degraded_session_id = lookup_active_stream_session_id(degraded_camera_id)

    with SessionLocal() as session:
        degraded_stream_session = session.get(StreamSession, degraded_session_id)
        degraded_camera = session.get(Camera, degraded_camera_id)
        assert degraded_stream_session is not None
        assert degraded_camera is not None
        degraded_stream_session.status = "degraded"
        degraded_stream_session.health_state = "degraded"
        degraded_stream_session.last_error = "Decode jitter exceeded threshold"
        degraded_camera.status = "degraded"
        degraded_camera.last_error = "Decode jitter exceeded threshold"
        session.add_all([degraded_stream_session, degraded_camera])
        session.commit()

    insert_platform_runtime_event(
        camera_id=healthy_camera_id,
        stream_session_id=healthy_session_id,
        event_type="alignment_warning",
        severity="warning",
        title="Healthy channel warning",
        detail="A healthy channel should outrank a degraded channel when event severity ties.",
        focus_reason="platform:healthy_warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
    )
    insert_platform_runtime_event(
        camera_id=degraded_camera_id,
        stream_session_id=degraded_session_id,
        event_type="alignment_warning",
        severity="warning",
        title="Degraded channel warning",
        detail="A slightly newer warning landed on a degraded channel.",
        focus_reason="platform:degraded_warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 6, tzinfo=UTC),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["focus"]["camera_id"] == healthy_camera_id


def test_realtime_dashboard_snapshot_persists_auto_focus_state_across_repeated_snapshots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    first_auto_camera_id = camera_ids[1]
    same_priority_camera_id = camera_ids[2]
    first_session_id = lookup_active_stream_session_id(first_auto_camera_id)
    second_session_id = lookup_active_stream_session_id(same_priority_camera_id)

    first_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=first_auto_camera_id,
            camera_slug="demo-02",
            stream_session_id=first_session_id,
            frame_timestamp_ms=1000,
            batch_sequence=11,
        ),
    )
    assert first_event_response.status_code == 202

    first_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_snapshot.status_code == 200
    first_body = first_snapshot.json()
    assert first_body["focus"]["camera_id"] == first_auto_camera_id

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        first_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert first_preference is not None
    first_focus_changed_at = first_preference.last_focus_changed_at
    assert first_focus_changed_at is not None

    second_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=same_priority_camera_id,
            camera_slug="demo-03",
            stream_session_id=second_session_id,
            frame_timestamp_ms=2000,
            batch_sequence=22,
            detail="A second warning arrived on another camera immediately after the first switch",
        ),
    )
    assert second_event_response.status_code == 202

    second_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert second_snapshot.status_code == 200
    second_body = second_snapshot.json()
    assert second_body["focus"]["camera_id"] == first_auto_camera_id
    assert second_body["focus"]["cooldown_active"] is True

    with SessionLocal() as session:
        second_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert second_preference is not None
    assert second_preference.locked_camera_id == first_auto_camera_id
    assert second_preference.last_focus_changed_at == first_focus_changed_at


def test_realtime_dashboard_snapshot_allows_switch_when_old_warning_ages_out_of_event_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    stale_warning_camera_id = camera_ids[1]
    fresh_warning_camera_id = camera_ids[2]
    stale_warning_session_id = lookup_active_stream_session_id(stale_warning_camera_id)
    fresh_warning_session_id = lookup_active_stream_session_id(fresh_warning_camera_id)

    first_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=stale_warning_camera_id,
            camera_slug="demo-02",
            stream_session_id=stale_warning_session_id,
            frame_timestamp_ms=1000,
            batch_sequence=31,
            detail="Old warning that should age out of the realtime event window",
        ),
    )
    assert first_event_response.status_code == 202

    first_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_snapshot.status_code == 200
    assert first_snapshot.json()["focus"]["camera_id"] == stale_warning_camera_id

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )
        assert preference is not None
        preference.last_focus_changed_at = datetime(2026, 3, 30, 8, 29, 0, tzinfo=UTC)
        session.add(preference)

        for offset in range(40):
            session.add(
                PlatformRuntimeEvent(
                    camera_id=None,
                    stream_session_id=None,
                    event_type=f"heartbeat-{offset}",
                    source_kind="platform",
                    severity="info",
                    title=f"Heartbeat {offset}",
                    detail="Background platform heartbeat",
                    focus_recommended=False,
                    focus_reason=None,
                    occurred_at=datetime(2026, 3, 30, 8, 30, 1, 100000, tzinfo=UTC) + timedelta(milliseconds=offset),
                )
            )
        session.commit()

    second_event_response = client.post(
        "/api/v1/results/ingest/batches",
        headers=EDGE_HEADERS,
        json=build_camera_ingest_payload(
            camera_id=fresh_warning_camera_id,
            camera_slug="demo-03",
            stream_session_id=fresh_warning_session_id,
            frame_timestamp_ms=2000,
            batch_sequence=41,
            detail="Fresh warning that should take focus after the old one ages out",
        ),
    )
    assert second_event_response.status_code == 202

    second_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert second_snapshot.status_code == 200
    assert second_snapshot.json()["focus"]["camera_id"] == fresh_warning_camera_id


def test_realtime_dashboard_snapshot_keeps_current_camera_when_its_best_event_matches_incoming_priority(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, camera_ids = build_operator_client(monkeypatch, tmp_path)
    current_camera_id = camera_ids[1]
    competing_camera_id = camera_ids[2]
    current_session_id = lookup_active_stream_session_id(current_camera_id)
    competing_session_id = lookup_active_stream_session_id(competing_camera_id)

    insert_platform_runtime_event(
        camera_id=current_camera_id,
        stream_session_id=current_session_id,
        event_type="current-camera-critical",
        severity="critical",
        title="Current camera critical event",
        detail="Older critical event on the current camera",
        focus_reason="platform:current-critical",
        occurred_at=datetime(2026, 3, 30, 8, 30, 4, tzinfo=UTC),
    )

    first_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert first_snapshot.status_code == 200
    assert first_snapshot.json()["focus"]["camera_id"] == current_camera_id

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )
        assert preference is not None
        preference.last_focus_changed_at = datetime(2026, 3, 30, 8, 29, 0, tzinfo=UTC)
        session.add(preference)
        session.commit()

    insert_platform_runtime_event(
        camera_id=current_camera_id,
        stream_session_id=current_session_id,
        event_type="current-camera-warning",
        severity="warning",
        title="Current camera warning",
        detail="Newer warning event on the current camera",
        focus_reason="platform:current-warning",
        occurred_at=datetime(2026, 3, 30, 8, 30, 6, tzinfo=UTC),
    )
    insert_platform_runtime_event(
        camera_id=competing_camera_id,
        stream_session_id=competing_session_id,
        event_type="competing-camera-critical",
        severity="critical",
        title="Competing camera critical event",
        detail="Critical event on another camera",
        focus_reason="platform:competing-critical",
        occurred_at=datetime(2026, 3, 30, 8, 30, 5, tzinfo=UTC),
    )

    second_snapshot = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert second_snapshot.status_code == 200
    assert second_snapshot.json()["focus"]["camera_id"] == current_camera_id


def test_realtime_dashboard_snapshot_includes_global_platform_runtime_events(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    insert_platform_runtime_event(
        camera_id=None,
        stream_session_id=None,
        event_type="system_warning",
        title="System warning",
        detail="Disk usage is high across the cluster",
        focus_recommended=False,
        focus_reason=None,
        occurred_at=datetime(2026, 3, 30, 8, 31, 0, tzinfo=UTC),
    )

    response = client.get("/api/v1/realtime/dashboard", headers=headers)

    assert response.status_code == 200
    body = response.json()
    global_platform_event = next(
        event
        for event in body["events"]
        if event["source_kind"] == "platform" and event["event_type"] == "system_warning"
    )
    assert global_platform_event["camera_id"] is None
    assert global_platform_event["title"] == "System warning"


def test_realtime_focus_patch_rejects_manual_modes_without_camera_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, _camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "manual_locked", "auto_follow_enabled": False},
    )

    assert response.status_code == 422
    assert "camera_id" in str(response.json())

    auto_follow_with_camera_response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "auto_follow", "camera_id": 1, "auto_follow_enabled": True},
    )

    assert auto_follow_with_camera_response.status_code == 422
    assert "camera_id" in str(auto_follow_with_camera_response.json())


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


def test_realtime_auto_follow_patch_returns_state_consistent_with_followup_dashboard(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    manual_response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "manual_locked", "camera_id": camera_id, "auto_follow_enabled": False},
    )
    assert manual_response.status_code == 200

    with SessionLocal() as session:
        operator_user_id = session.scalar(select(User.id).where(User.email == "operator@citymot.io"))
        manual_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert manual_preference is not None
    last_manual_override_at = manual_preference.last_manual_override_at
    assert last_manual_override_at is not None

    auto_follow_response = client.patch(
        "/api/v1/realtime/focus",
        headers=headers,
        json={"mode": "auto_follow", "auto_follow_enabled": True},
    )

    assert auto_follow_response.status_code == 200
    auto_follow_body = auto_follow_response.json()

    dashboard_response = client.get("/api/v1/realtime/dashboard", headers=headers)
    assert dashboard_response.status_code == 200
    dashboard_body = dashboard_response.json()
    assert auto_follow_body["mode"] == dashboard_body["focus"]["mode"]
    assert auto_follow_body["camera_id"] == dashboard_body["focus"]["camera_id"]
    assert auto_follow_body["cooldown_active"] == dashboard_body["focus"]["cooldown_active"]

    with SessionLocal() as session:
        auto_follow_preference = session.scalar(
            select(RealtimeOperatorPreference).where(RealtimeOperatorPreference.user_id == operator_user_id)
        )

    assert auto_follow_preference is not None
    assert auto_follow_preference.last_manual_override_at == last_manual_override_at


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
