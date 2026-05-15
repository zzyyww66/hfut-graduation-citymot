from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from apps.api.db.models import AuditLog, AnalysisResultVersion, Camera, EdgeNode, StreamSession, User
from apps.api.db.models.events import RegionRule, TrackEvent
from apps.api.db.session import SessionLocal
from apps.api.events.evaluator import RuleEvaluator, TrackPointData
from apps.api.events.service import get_or_create_evaluator, load_active_rules_for_camera
from tests.system.test_auth_api import bearer_headers, login, seed_canonical_role_user
from tests.system.test_devices_api import create_system_admin_client


def test_rule_changes_clear_realtime_evaluator_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    with SessionLocal() as session:
        node = EdgeNode(slug="node-events", name="Node Events", node_type="single_machine")
        session.add(node)
        session.flush()
        camera = Camera(
            slug="cam-events",
            name="Cam Events",
            edge_node_id=node.id,
            source_type="file",
            source_uri=str(tmp_path / "cam-events.mp4"),
        )
        session.add(camera)
        session.flush()
        camera_id = camera.id
        session.commit()

        cached = get_or_create_evaluator(
            camera_id=camera_id,
            stream_session_id=1,
            version_id=1,
            db=session,
        )

    response = client.post(
        "/api/v1/events/rules",
        headers=headers,
        json={
            "camera_id": camera_id,
            "name": "Main entrance",
            "rule_type": "region",
            "geometry": {"points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]},
            "config": {"dwell_threshold_seconds": 5},
        },
    )

    assert response.status_code == 201

    with SessionLocal() as session:
        refreshed = get_or_create_evaluator(
            camera_id=camera_id,
            stream_session_id=1,
            version_id=1,
            db=session,
        )

    assert refreshed is not cached
    assert isinstance(refreshed, RuleEvaluator)


def test_delete_rule_clears_realtime_evaluator_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    with SessionLocal() as session:
        node = EdgeNode(slug="node-delete-events", name="Node Delete Events", node_type="single_machine")
        session.add(node)
        session.flush()
        camera = Camera(
            slug="cam-delete-events",
            name="Cam Delete Events",
            edge_node_id=node.id,
            source_type="file",
            source_uri=str(tmp_path / "cam-delete-events.mp4"),
        )
        session.add(camera)
        session.flush()
        rule = RegionRule(
            camera_id=camera.id,
            name="Temporary rule",
            rule_type="region",
            geometry={"points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]},
            config={"dwell_threshold_seconds": 5},
        )
        session.add(rule)
        session.flush()
        camera_id = camera.id
        rule_id = rule.id
        session.commit()

        cached = get_or_create_evaluator(
            camera_id=camera_id,
            stream_session_id=1,
            version_id=1,
            db=session,
        )

    response = client.delete(f"/api/v1/events/rules/{rule_id}", headers=headers)

    assert response.status_code == 204

    with SessionLocal() as session:
        refreshed = get_or_create_evaluator(
            camera_id=camera_id,
            stream_session_id=1,
            version_id=1,
            db=session,
        )

    assert refreshed is not cached
    assert isinstance(refreshed, RuleEvaluator)


def test_auto_behavior_rule_is_not_loaded_as_user_region(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    create_system_admin_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        node = EdgeNode(slug="node-auto-rule", name="Node Auto Rule", node_type="single_machine")
        session.add(node)
        session.flush()
        camera = Camera(
            slug="cam-auto-rule",
            name="Cam Auto Rule",
            edge_node_id=node.id,
            source_type="file",
            source_uri=str(tmp_path / "cam-auto-rule.mp4"),
        )
        session.add(camera)
        session.flush()
        auto_rule = RegionRule(
            camera_id=camera.id,
            name="__behavior_auto__",
            rule_type="region",
            geometry={"points": [[0, 0], [1, 0], [1, 1], [0, 1]]},
            status="active",
            config={"auto_generated": True},
        )
        user_rule = RegionRule(
            camera_id=camera.id,
            name="User region",
            rule_type="region",
            geometry={"points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]},
            status="active",
            config=None,
        )
        session.add_all([auto_rule, user_rule])
        session.flush()
        user_rule_id = int(user_rule.id)
        camera_id = int(camera.id)
        session.commit()

        snapshots = load_active_rules_for_camera(session, camera_id)

    assert [snapshot.rule_id for snapshot in snapshots] == [user_rule_id]


def test_rule_statistics_counts_events_by_rule(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)
    base = datetime(2026, 3, 30, 8, 0, tzinfo=UTC)

    with SessionLocal() as session:
        node = EdgeNode(slug="node-rule-stats", name="Node Rule Stats", node_type="single_machine")
        session.add(node)
        session.flush()
        camera = Camera(
            slug="cam-rule-stats",
            name="Cam Rule Stats",
            edge_node_id=node.id,
            source_type="file",
            source_uri=str(tmp_path / "cam-rule-stats.mp4"),
        )
        session.add(camera)
        session.flush()
        stream_session = StreamSession(
            camera_id=camera.id,
            status="running",
            health_state="healthy",
            reconnect_attempts=0,
            reconnect_backoff_seconds=5,
            normalized_source={"source_type": "file", "resolved_uri": str(tmp_path / "cam-rule-stats.mp4")},
            started_at=base,
            last_heartbeat_at=base,
        )
        version = AnalysisResultVersion(
            slug="rule-stats-version",
            source_type="offline_reanalysis",
            display_name="Rule Stats Version",
            is_active=True,
        )
        rule = RegionRule(
            camera_id=camera.id,
            name="Entrance rule",
            rule_type="region",
            geometry={"points": [[0, 0], [1, 0], [1, 1], [0, 1]]},
            status="active",
            config=None,
        )
        session.add_all([stream_session, version, rule])
        session.flush()
        session.add_all([
            TrackEvent(
                camera_id=camera.id,
                analysis_result_version_id=version.id,
                stream_session_id=stream_session.id,
                rule_id=rule.id,
                track_id=1,
                event_type="region_entry",
                occurred_at=base + timedelta(seconds=1),
                detail=None,
            ),
            TrackEvent(
                camera_id=camera.id,
                analysis_result_version_id=version.id,
                stream_session_id=stream_session.id,
                rule_id=rule.id,
                track_id=1,
                event_type="dwell",
                occurred_at=base + timedelta(seconds=2),
                detail={"dwell_seconds": 5.0},
            ),
            TrackEvent(
                camera_id=camera.id,
                analysis_result_version_id=version.id,
                stream_session_id=stream_session.id,
                rule_id=rule.id,
                track_id=2,
                event_type="region_entry",
                occurred_at=base + timedelta(seconds=3),
                detail=None,
            ),
        ])
        camera_id = int(camera.id)
        session.commit()

    response = client.get(
        "/api/v1/events/statistics/rules",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "start": base.isoformat(),
            "end": (base + timedelta(minutes=1)).isoformat(),
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["items"] == [
        {
            "rule_id": body["items"][0]["rule_id"],
            "rule_name": "Entrance rule",
            "rule_type": "region",
            "camera_id": camera_id,
            "event_count": 3,
            "region_entry_count": 2,
            "region_exit_count": 0,
            "line_crossing_count": 0,
            "dwell_event_count": 1,
            "unique_track_count": 2,
        }
    ]


def test_default_evaluator_does_not_emit_behavior_events(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    create_system_admin_client(monkeypatch, tmp_path)

    evaluator = RuleEvaluator([])
    events = []
    base = datetime(2026, 3, 30, 8, 0, tzinfo=UTC)
    for index in range(30):
        point = 0.1 + index * 0.002
        if index >= 25:
            point += (index - 24) * 0.08
        events.extend(
            evaluator.evaluate_frame(
                [TrackPointData(track_id=7, x=point, y=0.5)],
                base + timedelta(seconds=index),
            )
        )

    assert events == []


def test_system_admin_can_create_custom_lower_user(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    response = client.post(
        "/api/v1/system/users",
        headers=headers,
        json={
            "email": "demo-operator@citymot.io",
            "display_name": "Demo Operator",
            "password": "demo-pass-123",
            "role_slugs": [],
            "permission_slugs": ["devices:view"],
            "is_active": True,
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "demo-operator@citymot.io"
    assert any(role.startswith("custom_user_") for role in body["roles"])

    with SessionLocal() as session:
        user = session.scalar(
            select(User).where(User.email == "demo-operator@citymot.io")
        )
        assert user is not None
        permissions = {
            permission.slug
            for role in user.roles
            for permission in role.permissions
        }
        assert permissions == {"devices:view"}

        audit_log = session.scalar(
            select(AuditLog).where(
                AuditLog.action == "user.create",
                AuditLog.resource_type == "user",
                AuditLog.resource_id == str(user.id),
            )
        )
        assert audit_log is not None


def test_create_user_rejects_mixed_role_and_custom_permissions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    headers = bearer_headers(access_token)

    response = client.post(
        "/api/v1/system/users",
        headers=headers,
        json={
            "email": "mixed-grants@citymot.io",
            "display_name": "Mixed Grants",
            "password": "mixed-pass-123",
            "role_slugs": ["monitoring_operator"],
            "permission_slugs": ["devices:view"],
            "is_active": True,
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "请选择角色授权或自定义权限，不要同时选择"


def test_monitoring_operator_can_list_event_cameras_without_device_permission(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, access_token = create_system_admin_client(monkeypatch, tmp_path)
    admin_headers = bearer_headers(access_token)

    created_camera = client.post(
        "/api/v1/devices/cameras",
        headers=admin_headers,
        json={
            "slug": "event-cam-01",
            "name": "Event Camera 01",
            "source_type": "file",
            "source_uri": str(tmp_path / "event-cam-01.mp4"),
        },
    )
    assert created_camera.status_code == 201

    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator-events@citymot.io",
            password="operator-pass",
            display_name="Events Operator",
        )

    operator_session = login(client, "operator-events@citymot.io", "operator-pass")
    headers = bearer_headers(str(operator_session["access_token"]))

    cameras_response = client.get("/api/v1/events/cameras", headers=headers)
    assert cameras_response.status_code == 200
    assert cameras_response.json() == [
        {"id": created_camera.json()["id"], "slug": "event-cam-01", "name": "Event Camera 01"}
    ]

    devices_response = client.get("/api/v1/devices/cameras", headers=headers)
    assert devices_response.status_code == 403


def test_non_admin_can_create_user_with_subset_permissions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _ = create_system_admin_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator-subset@citymot.io",
            password="operator-pass",
            display_name="Subset Operator",
        )

    operator_session = login(client, "operator-subset@citymot.io", "operator-pass")
    headers = bearer_headers(str(operator_session["access_token"]))

    roles_response = client.get("/api/v1/system/roles", headers=headers)
    assert roles_response.status_code == 200
    assert [role["slug"] for role in roles_response.json()] == ["monitoring_operator"]

    permissions_response = client.get("/api/v1/system/permissions", headers=headers)
    assert permissions_response.status_code == 200
    assert {
        permission["slug"] for permission in permissions_response.json()
    } == {"overview:view", "realtime:view", "history:view", "events:view"}

    created = client.post(
        "/api/v1/system/users",
        headers=headers,
        json={
            "email": "lower-operator@citymot.io",
            "display_name": "Lower Operator",
            "password": "lower-pass-123",
            "role_slugs": [],
            "permission_slugs": ["overview:view", "realtime:view"],
            "is_active": True,
        },
    )

    assert created.status_code == 201
    assert created.json()["email"] == "lower-operator@citymot.io"


def test_non_admin_cannot_create_user_with_higher_role(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _ = create_system_admin_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        seed_canonical_role_user(
            session,
            role_slug="monitoring_operator",
            email="operator-forbidden@citymot.io",
            password="operator-pass",
            display_name="Forbidden Operator",
        )

    operator_session = login(client, "operator-forbidden@citymot.io", "operator-pass")
    response = client.post(
        "/api/v1/system/users",
        headers=bearer_headers(str(operator_session["access_token"])),
        json={
            "email": "bad-admin@citymot.io",
            "display_name": "Bad Admin",
            "password": "bad-admin-pass",
            "role_slugs": ["system_admin"],
            "permission_slugs": [],
            "is_active": True,
        },
    )

    assert response.status_code == 403
