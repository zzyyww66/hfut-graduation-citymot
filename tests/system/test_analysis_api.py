from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from apps.api.analysis import runner as analysis_runner
from apps.api.analysis.worker import recover_stale_analysis_jobs, run_analysis_queue_once
from apps.api.db.models import AnalysisJob, AnalysisJobRun, AnalysisResultVersion
from apps.api.db.session import SessionLocal
from tests.system.test_history_api import HISTORY_ANCHOR_AT, HISTORY_BASE, _format_api_datetime, seed_history_window
from tests.system.test_realtime_api import build_operator_client


def test_history_analysis_job_routes_create_list_and_read_jobs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(
        client,
        tmp_path,
        camera_id=camera_id,
        stream_session_id=stream_session_id,
    )

    create_response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_ANCHOR_AT - timedelta(seconds=6)),
            "window_end": _format_api_datetime(HISTORY_ANCHOR_AT + timedelta(seconds=6)),
            "base_result_version_id": base_result_version_id,
            "requested_note": "phase8 smoke test",
        },
    )

    assert create_response.status_code == 202
    created_job = create_response.json()
    assert created_job["status"] == "queued"
    assert created_job["job_type"] == "offline_reanalysis"
    assert created_job["target_result_version"]["source_type"] == "offline_reanalysis"

    list_response = client.get("/api/v1/history/analysis-jobs", headers=headers)
    assert list_response.status_code == 200
    assert list_response.json()[0]["id"] == created_job["id"]

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["id"] == created_job["id"]


def test_history_analysis_job_create_rejects_windows_without_recording_coverage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    missing_anchor = HISTORY_ANCHOR_AT + timedelta(hours=1)

    response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(missing_anchor),
            "window_start": _format_api_datetime(missing_anchor - timedelta(seconds=6)),
            "window_end": _format_api_datetime(missing_anchor + timedelta(seconds=6)),
        },
    )

    assert response.status_code == 422
    assert "recording coverage" in response.json()["detail"].lower()


def test_history_analysis_job_background_worker_succeeds_and_activates_result_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    def fake_run_offline_reanalysis_job(*, camera_id: int, stream_session_id: int | None, target_result_version_id: int, **_kwargs):
        return [
            analysis_runner.ReanalysisBatch(
                camera_id=camera_id,
                camera_slug=f"camera-{camera_id}",
                stream_session_id=stream_session_id or 1,
                dataset_slug="offline-phase8",
                dataset_started_at=HISTORY_BASE,
                batch_sequence=1,
                frames=[
                    analysis_runner.ReanalysisFrameRecord(
                        frame_index=1,
                        frame_timestamp_ms=12_000,
                        detections=[],
                        tracks=[{"track_id": 88, "bbox": [1.0, 2.0, 30.0, 40.0], "score": 0.91, "class_id": 0}],
                        track_points=[{"track_id": 88, "anchor_x": 15.0, "anchor_y": 20.0}],
                        events=[],
                    )
                ],
            )
        ]

    monkeypatch.setattr(analysis_runner, "run_offline_reanalysis_job", fake_run_offline_reanalysis_job)

    create_response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_ANCHOR_AT - timedelta(seconds=6)),
            "window_end": _format_api_datetime(HISTORY_ANCHOR_AT + timedelta(seconds=6)),
            "base_result_version_id": base_result_version_id,
        },
    )
    created_job = create_response.json()
    assert created_job["status"] == "queued"

    assert run_analysis_queue_once(worker_id="phase8-test-worker") == 1

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["status"] == "succeeded"
    assert detail_response.json()["progress_percent"] == 100

    workspace_response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "result_version_id": created_job["target_result_version"]["id"],
        },
    )
    assert workspace_response.status_code == 200
    assert workspace_response.json()["selected_result_version"]["id"] == created_job["target_result_version"]["id"]
    assert workspace_response.json()["selected_result_version"]["availability_state"] == "covered"
    assert workspace_response.json()["overlays"][0]["result_version_id"] == created_job["target_result_version"]["id"]
    assert workspace_response.json()["recent_analysis_jobs"][0]["status"] == "succeeded"


def test_failed_analysis_job_keeps_target_version_unselectable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    def fake_run_offline_reanalysis_job(**_kwargs):
        raise RuntimeError("offline worker failed")

    monkeypatch.setattr(analysis_runner, "run_offline_reanalysis_job", fake_run_offline_reanalysis_job)

    create_response = client.post(
        "/api/v1/history/analysis-jobs",
        headers=headers,
        json={
            "primary_camera_id": camera_id,
            "camera_ids": [camera_id],
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "window_start": _format_api_datetime(HISTORY_ANCHOR_AT - timedelta(seconds=6)),
            "window_end": _format_api_datetime(HISTORY_ANCHOR_AT + timedelta(seconds=6)),
            "base_result_version_id": base_result_version_id,
        },
    )
    created_job = create_response.json()

    assert run_analysis_queue_once(worker_id="phase8-test-worker") == 1

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["status"] == "failed"
    assert detail_response.json()["failure_reason"] == "offline worker failed"
    assert detail_response.json()["failure_stage"] == "tracker_execution"

    workspace_response = client.get(
        "/api/v1/history/workspace",
        headers=headers,
        params={
            "camera_ids": camera_id,
            "anchor_at": _format_api_datetime(HISTORY_ANCHOR_AT),
            "result_version_id": created_job["target_result_version"]["id"],
        },
    )
    body = workspace_response.json()
    assert body["selected_result_version"]["id"] == created_job["target_result_version"]["id"]
    assert body["selected_result_version"]["is_selectable"] is False
    assert body["selected_result_version"]["availability_state"] == "incomplete"
    assert "incomplete" in " ".join(body["detail_summary"]["notes"]).lower()


def test_recover_stale_analysis_jobs_requeues_processing_runs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _client, _headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        target_version = AnalysisResultVersion(
            slug="offline-stale-v1",
            source_type="offline_reanalysis",
            display_name="Offline Stale V1",
            is_active=False,
        )
        session.add(target_version)
        session.flush()

        job = AnalysisJob(
            requested_by_user_id=1,
            job_type="offline_reanalysis",
            status="processing",
            primary_camera_id=camera_id,
            requested_camera_ids=[camera_id],
            requested_anchor_at=HISTORY_ANCHOR_AT,
            window_start=HISTORY_ANCHOR_AT - timedelta(seconds=5),
            window_end=HISTORY_ANCHOR_AT + timedelta(seconds=5),
            base_result_version_id=None,
            target_result_version_id=target_version.id,
            progress_percent=40,
        )
        session.add(job)
        session.flush()
        session.add(
            AnalysisJobRun(
                analysis_job_id=job.id,
                attempt_number=1,
                worker_id="worker-a",
                status="processing",
                heartbeat_at=datetime.now(UTC) - timedelta(seconds=300),
            )
        )
        session.commit()

        requeued = recover_stale_analysis_jobs(session, now=datetime.now(UTC))
        refreshed_job = session.get(AnalysisJob, job.id)

    assert requeued == 1
    assert refreshed_job is not None
    assert refreshed_job.status == "queued"
    assert refreshed_job.progress_percent == 40
