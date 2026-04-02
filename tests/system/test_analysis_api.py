from __future__ import annotations

import subprocess
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from apps.api.analysis import runner as analysis_runner
from apps.api.analysis import runtime as analysis_runtime
from apps.api.analysis import worker as analysis_worker
from apps.api.analysis.worker import recover_stale_analysis_jobs, run_analysis_queue_once
from apps.api.db.models import AnalysisJob, AnalysisJobRun, AnalysisResultVersion, Camera, RecordingSegment, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.history.media import HistorySegmentHlsProvider
from tests.system.test_history_api import (
    HISTORY_ANCHOR_AT,
    HISTORY_BASE,
    HISTORY_CLIP_READY_END,
    HISTORY_CLIP_READY_START,
    _format_api_datetime,
    seed_history_window,
)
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


def test_history_analysis_job_worker_uses_resolved_historical_stream_session_for_stopped_ingest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    with SessionLocal() as session:
        historical_session = session.get(StreamSession, stream_session_id)
        assert historical_session is not None
        historical_session.status = "stopped"
        historical_session.stopped_at = HISTORY_BASE + timedelta(seconds=20)
        session.commit()

    captured: dict[str, int | None] = {}

    def fake_run_offline_reanalysis_job(
        *,
        camera_id: int,
        stream_session_id: int | None,
        target_result_version_id: int,
        **_kwargs,
    ):
        captured["stream_session_id"] = stream_session_id
        return [
            analysis_runner.ReanalysisBatch(
                camera_id=camera_id,
                camera_slug=f"camera-{camera_id}",
                stream_session_id=int(stream_session_id or -1),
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

    assert run_analysis_queue_once(worker_id="phase8-test-worker") == 1

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["status"] == "succeeded"
    assert captured["stream_session_id"] == stream_session_id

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
    assert workspace_response.json()["selected_result_version"]["availability_state"] == "covered"


def test_failed_analysis_job_keeps_target_version_unselectable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    def fake_run_offline_reanalysis_job(**_kwargs):
        raise analysis_runner.RunnerPreparationError("history media preparation failed")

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
    assert detail_response.json()["failure_reason"] == "history media preparation failed"
    assert detail_response.json()["failure_stage"] == "runner_preparation"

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


def test_failed_analysis_job_uses_tracker_execution_stage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    def fake_run_offline_reanalysis_job(**_kwargs):
        raise analysis_runner.TrackerExecutionError("tracker runtime failed")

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
    assert detail_response.json()["failure_stage"] == "tracker_execution"


def test_failed_analysis_job_uses_result_ingest_stage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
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

    def fake_ingest_reanalysis_batch(**_kwargs):
        raise analysis_worker.AnalysisResultIngestError("result ingest failed")

    monkeypatch.setattr(analysis_runner, "run_offline_reanalysis_job", fake_run_offline_reanalysis_job)
    monkeypatch.setattr(analysis_worker, "_ingest_reanalysis_batch", fake_ingest_reanalysis_batch)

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
    assert detail_response.json()["failure_stage"] == "result_ingest"


def test_failed_analysis_job_uses_job_setup_stage_when_camera_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    base_result_version_id = seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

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

    missing_camera_id = camera_id + 99999
    with SessionLocal() as session:
        job = session.get(AnalysisJob, created_job["id"])
        assert job is not None
        job.requested_camera_ids = [missing_camera_id]
        session.commit()

    assert run_analysis_queue_once(worker_id="phase8-test-worker") == 1

    detail_response = client.get(f"/api/v1/history/analysis-jobs/{created_job['id']}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["status"] == "failed"
    assert detail_response.json()["failure_stage"] == "job_setup"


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


def test_mark_job_terminal_does_not_clobber_stale_requeued_job(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _client, _headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        target_version = AnalysisResultVersion(
            slug="offline-terminal-race-v1",
            source_type="offline_reanalysis",
            display_name="Offline Terminal Race V1",
            is_active=False,
        )
        session.add(target_version)
        session.flush()

        stale_token = datetime.now(UTC) - timedelta(seconds=300)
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
            updated_at=stale_token,
        )
        session.add(job)
        session.flush()
        run = AnalysisJobRun(
            analysis_job_id=job.id,
            attempt_number=1,
            worker_id="worker-a",
            status="processing",
            heartbeat_at=stale_token,
            started_at=stale_token,
        )
        session.add(run)
        session.commit()
        target_version_id = target_version.id
        job_id = job.id
        run_id = run.id

        lease = analysis_worker.AnalysisJobLease(
            job_id=job_id,
            run_id=run_id,
            worker_id="worker-a",
            claim_token=stale_token,
        )

        assert recover_stale_analysis_jobs(session, now=datetime.now(UTC)) == 1

    assert (
        analysis_worker._mark_job_terminal(
            lease=lease,
            status="succeeded",
            activate_target_version=True,
        )
        is False
    )

    with SessionLocal() as session:
        refreshed_job = session.get(AnalysisJob, lease.job_id)
        refreshed_run = session.get(AnalysisJobRun, lease.run_id)
        refreshed_target = session.get(AnalysisResultVersion, target_version_id)

    assert refreshed_job is not None
    assert refreshed_job.status == "queued"
    assert refreshed_job.failure_stage == "worker_lease"
    assert refreshed_job.finished_at is None
    assert refreshed_run is not None
    assert refreshed_run.status == "failed"
    assert refreshed_run.failure_stage == "worker_lease"
    assert refreshed_target is not None
    assert refreshed_target.is_active is False


def test_analysis_job_heartbeat_refreshes_processing_lease(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _client, _headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        target_version = AnalysisResultVersion(
            slug="offline-heartbeat-v1",
            source_type="offline_reanalysis",
            display_name="Offline Heartbeat V1",
            is_active=False,
        )
        session.add(target_version)
        session.flush()

        claim_token = datetime.now(UTC) - timedelta(seconds=5)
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
            progress_percent=5,
            updated_at=claim_token,
        )
        session.add(job)
        session.flush()
        run = AnalysisJobRun(
            analysis_job_id=job.id,
            attempt_number=1,
            worker_id="worker-a",
            status="processing",
            heartbeat_at=claim_token,
            started_at=claim_token,
        )
        session.add(run)
        session.commit()
        job_id = job.id
        run_id = run.id

    lease = analysis_worker.AnalysisJobLease(
        job_id=job_id,
        run_id=run_id,
        worker_id="worker-a",
        claim_token=claim_token,
    )
    monkeypatch.setattr(analysis_worker, "_analysis_lease_heartbeat_interval_seconds", lambda: 0.05)
    with analysis_worker._analysis_job_heartbeat(lease=lease):
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with SessionLocal() as polling_session:
                refreshed_job = polling_session.get(AnalysisJob, job_id)
                refreshed_run = polling_session.get(AnalysisJobRun, run_id)
            if (
                refreshed_job is not None
                and analysis_worker._normalize_utc(refreshed_job.updated_at) > claim_token
                and refreshed_run is not None
                and refreshed_run.heartbeat_at is not None
                and analysis_worker._normalize_utc(refreshed_run.heartbeat_at) > claim_token
            ):
                break
            time.sleep(0.02)
        else:
            pytest.fail("Timed out waiting for analysis heartbeat refresh")

    with SessionLocal() as session:
        refreshed_job = session.get(AnalysisJob, job_id)
        refreshed_run = session.get(AnalysisJobRun, run_id)

    assert refreshed_job is not None
    assert refreshed_run is not None
    assert analysis_worker._normalize_utc(refreshed_job.updated_at) > claim_token
    assert refreshed_run.heartbeat_at is not None
    assert analysis_worker._normalize_utc(refreshed_run.heartbeat_at) > claim_token


def test_runner_uses_frozen_platform_baseline_contract(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=9001)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    commands: list[list[str]] = []

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        commands.append(command)
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout="0.000000\n",
                stderr="",
            )
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            frames_root.mkdir(parents=True, exist_ok=True)
            (frames_root / "000001.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            labels_dir = run_root / "offline-reanalysis" / "labels"
            labels_dir.mkdir(parents=True, exist_ok=True)
            (labels_dir / "result.txt").write_text("1,7,10,20,30,40,0.95,0\n", encoding="utf-8")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setattr(
        analysis_runner,
        "_resolve_effective_covered_media_start",
        lambda **_kwargs: HISTORY_BASE,
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "detector", "detector-frozen")
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "reid", "reid-frozen")
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker", "tracker-frozen")
    monkeypatch.setitem(
        analysis_runner.PHASE_ONE_TRACKING_BASELINE,
        "tracker_config",
        str(tracker_config),
    )
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        batches = analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=17,
            camera_slug="demo-17",
            stream_session_id=None,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(seconds=3),
            target_result_version_id=321,
        )

    assert len(commands) == 3
    assert commands[0][0] == "ffprobe"
    assert commands[1][0] == "ffmpeg"
    track_command = commands[2]
    assert track_command[:6] == ["uv", "run", "python", "-m", "boxmot.engine.cli", "track"]
    assert "detector-frozen" in track_command
    assert "reid-frozen" in track_command
    assert "tracker-frozen" in track_command
    assert "--tracker-config" in track_command
    assert track_command[track_command.index("--tracker-config") + 1] == str(tracker_config.resolve())
    assert len(batches) == 1
    assert batches[0].stream_session_id == 9001
    assert batches[0].frames[0].tracks[0]["track_id"] == 7


def test_runner_preserves_source_frame_timestamps_and_empty_frames(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=111)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout="0.000000\n0.040000\n0.080000\n",
                stderr="",
            )
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            frames_root.mkdir(parents=True, exist_ok=True)
            for frame_index in range(1, 4):
                (frames_root / f"{frame_index:06d}.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            labels_dir = run_root / "offline-reanalysis" / "labels"
            labels_dir.mkdir(parents=True, exist_ok=True)
            (labels_dir / "result.txt").write_text("2,7,10,20,30,40,0.95,0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setattr(
        analysis_runner,
        "_resolve_effective_covered_media_start",
        lambda **_kwargs: HISTORY_BASE,
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        batches = analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=17,
            camera_slug="demo-17",
            stream_session_id=None,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(milliseconds=120),
            target_result_version_id=321,
        )

    assert len(batches) == 1
    assert [frame.frame_index for frame in batches[0].frames] == [1, 2, 3]
    assert [frame.frame_timestamp_ms for frame in batches[0].frames] == [0, 40, 80]
    assert batches[0].frames[0].tracks == []
    assert batches[0].frames[1].tracks[0]["track_id"] == 7
    assert batches[0].frames[2].tracks == []


def test_runner_threads_resolved_stream_session_id_through_provider_calls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")
    provider_calls: list[tuple[str, int | None]] = []

    class FakeHistoryProvider:
        def materialize_window(self, *_args, stream_session_id: int | None, **_kwargs):
            provider_calls.append(("materialize_window", stream_session_id))
            return SimpleNamespace(stream_session_id=stream_session_id)

        def resolve_asset_path(self, *_args, stream_session_id: int | None, **_kwargs):
            provider_calls.append(("resolve_asset_path", stream_session_id))
            return playlist_path

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout="0.000000\n",
                stderr="",
            )
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            frames_root.mkdir(parents=True, exist_ok=True)
            (frames_root / "000001.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            labels_dir = run_root / "offline-reanalysis" / "labels"
            labels_dir.mkdir(parents=True, exist_ok=True)
            (labels_dir / "result.txt").write_text("1,7,10,20,30,40,0.95,0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setattr(
        analysis_runner,
        "_resolve_effective_covered_media_start",
        lambda **_kwargs: HISTORY_BASE,
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        batches = analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=19,
            camera_slug="demo-19",
            stream_session_id=4321,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(milliseconds=40),
            target_result_version_id=987,
        )

    assert provider_calls == [
        ("materialize_window", 4321),
        ("resolve_asset_path", 4321),
    ]
    assert batches[0].stream_session_id == 4321


def test_runner_offsets_frame_timestamps_when_window_starts_before_history_coverage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    del client
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    with SessionLocal() as session:
        existing_segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera_id)
        ).all()
        for segment in existing_segments:
            session.delete(segment)
        session.flush()
        session.add(
            RecordingSegment(
                camera_id=camera_id,
                stream_session_id=stream_session_id,
                segment_index=0,
                start_timestamp=HISTORY_BASE + timedelta(seconds=2),
                end_timestamp=HISTORY_BASE + timedelta(seconds=4),
                local_path=str(tmp_path / "segment-000000"),
                container="jpeg_sequence",
                codec="jpeg",
                fps=25.0,
                frame_count=50,
                duration_seconds=2.0,
                status="finalized",
                integrity_flag="ok",
            )
        )
        session.commit()

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=stream_session_id)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout="0.000000\n0.040000\n",
                stderr="",
            )
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            frames_root.mkdir(parents=True, exist_ok=True)
            for frame_index in range(1, 3):
                (frames_root / f"{frame_index:06d}.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            labels_dir = run_root / "offline-reanalysis" / "labels"
            labels_dir.mkdir(parents=True, exist_ok=True)
            (labels_dir / "result.txt").write_text("1,7,10,20,30,40,0.95,0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        batches = analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=camera_id,
            camera_slug="demo-01",
            stream_session_id=stream_session_id,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(seconds=4),
            target_result_version_id=432,
        )

    assert len(batches) == 1
    assert [frame.frame_timestamp_ms for frame in batches[0].frames] == [2000, 2040]


def test_runner_preserves_internal_recording_gaps_in_frame_timestamps(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    del client
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    with SessionLocal() as session:
        existing_segments = session.scalars(
            select(RecordingSegment).where(RecordingSegment.camera_id == camera_id)
        ).all()
        for segment in existing_segments:
            session.delete(segment)
        session.flush()
        session.add_all(
            [
                RecordingSegment(
                    camera_id=camera_id,
                    stream_session_id=stream_session_id,
                    segment_index=0,
                    start_timestamp=HISTORY_BASE,
                    end_timestamp=HISTORY_BASE + timedelta(milliseconds=80),
                    local_path=str(tmp_path / "segment-000000"),
                    container="jpeg_sequence",
                    codec="jpeg",
                    fps=25.0,
                    frame_count=2,
                    duration_seconds=0.08,
                    status="finalized",
                    integrity_flag="ok",
                ),
                RecordingSegment(
                    camera_id=camera_id,
                    stream_session_id=stream_session_id,
                    segment_index=1,
                    start_timestamp=HISTORY_BASE + timedelta(milliseconds=200),
                    end_timestamp=HISTORY_BASE + timedelta(milliseconds=280),
                    local_path=str(tmp_path / "segment-000001"),
                    container="jpeg_sequence",
                    codec="jpeg",
                    fps=25.0,
                    frame_count=2,
                    duration_seconds=0.08,
                    status="finalized",
                    integrity_flag="ok",
                ),
            ]
        )
        session.commit()

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=stream_session_id)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout="0.000000\n0.040000\n0.080000\n0.120000\n",
                stderr="",
            )
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            frames_root.mkdir(parents=True, exist_ok=True)
            for frame_index in range(1, 5):
                (frames_root / f"{frame_index:06d}.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            labels_dir = run_root / "offline-reanalysis" / "labels"
            labels_dir.mkdir(parents=True, exist_ok=True)
            (labels_dir / "result.txt").write_text("4,7,10,20,30,40,0.95,0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        batches = analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=camera_id,
            camera_slug="demo-01",
            stream_session_id=stream_session_id,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(milliseconds=280),
            target_result_version_id=433,
        )

    assert len(batches) == 1
    assert [frame.frame_timestamp_ms for frame in batches[0].frames] == [0, 40, 200, 240]
    assert batches[0].frames[3].tracks[0]["track_id"] == 7


def test_runner_returns_covered_empty_batches_when_tracker_emits_no_labels(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=222)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout="0.000000\n0.050000\n0.100000\n",
                stderr="",
            )
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            frames_root.mkdir(parents=True, exist_ok=True)
            for frame_index in range(1, 4):
                (frames_root / f"{frame_index:06d}.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            (run_root / "offline-reanalysis").mkdir(parents=True, exist_ok=True)
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setattr(
        analysis_runner,
        "_resolve_effective_covered_media_start",
        lambda **_kwargs: HISTORY_BASE,
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        batches = analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=18,
            camera_slug="demo-18",
            stream_session_id=None,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(milliseconds=150),
            target_result_version_id=654,
        )

    assert len(batches) == 1
    assert [frame.frame_timestamp_ms for frame in batches[0].frames] == [0, 50, 100]
    assert all(frame.tracks == [] for frame in batches[0].frames)
    assert all(frame.track_points == [] for frame in batches[0].frames)


def test_mark_job_terminal_failure_keeps_existing_active_target_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _client, _headers, camera_id, _stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)

    with SessionLocal() as session:
        claim_token = datetime.now(UTC) - timedelta(seconds=1)
        target_version = AnalysisResultVersion(
            slug="offline-failure-preserve-active-v1",
            source_type="offline_reanalysis",
            display_name="Offline Failure Preserve Active V1",
            is_active=True,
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
            progress_percent=10,
            updated_at=claim_token,
        )
        session.add(job)
        session.flush()
        run = AnalysisJobRun(
            analysis_job_id=job.id,
            attempt_number=1,
            worker_id="worker-a",
            status="processing",
            heartbeat_at=claim_token,
            started_at=claim_token,
        )
        session.add(run)
        session.commit()

        lease = analysis_worker.AnalysisJobLease(
            job_id=job.id,
            run_id=run.id,
            worker_id="worker-a",
            claim_token=claim_token,
        )
        target_version_id = target_version.id

    assert (
        analysis_worker._mark_job_terminal(
            lease=lease,
            status="failed",
            failure_reason="tracker failed",
            failure_stage="tracker_execution",
            activate_target_version=False,
        )
        is True
    )

    with SessionLocal() as session:
        refreshed_target = session.get(AnalysisResultVersion, target_version_id)
        refreshed_job = session.get(AnalysisJob, lease.job_id)
        refreshed_run = session.get(AnalysisJobRun, lease.run_id)

    assert refreshed_target is not None
    assert refreshed_target.is_active is True
    assert refreshed_job is not None
    assert refreshed_job.status == "failed"
    assert refreshed_run is not None
    assert refreshed_run.status == "failed"


def test_analysis_runtime_loop_recovers_after_worker_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = analysis_runtime.AnalysisRuntimeManager()
    call_count = 0
    waits: list[float] = []

    def fake_run_analysis_queue_once(*, worker_id: str) -> int:
        nonlocal call_count
        assert worker_id == "phase8-runtime-worker"
        call_count += 1
        if call_count == 1:
            raise RuntimeError("simulated worker crash")
        manager._stop_event.set()
        return 1

    monkeypatch.setattr(analysis_runtime, "run_analysis_queue_once", fake_run_analysis_queue_once)
    monkeypatch.setattr(
        analysis_runtime,
        "get_settings",
        lambda: SimpleNamespace(analysis_job_lease_seconds=3.0),
    )
    monkeypatch.setattr(
        manager._stop_event,
        "wait",
        lambda timeout: waits.append(float(timeout)) or False,
    )

    manager._run_loop()

    assert call_count == 2
    assert waits
    assert waits[0] >= 1.0


def test_analysis_runtime_stop_then_start_during_idle_wait_restarts_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = analysis_runtime.AnalysisRuntimeManager()
    first_call_completed = threading.Event()
    restarted_call_completed = threading.Event()
    call_count = 0

    def fake_run_analysis_queue_once(*, worker_id: str) -> int:
        nonlocal call_count
        assert worker_id == "phase8-runtime-worker"
        call_count += 1
        if call_count == 1:
            first_call_completed.set()
            return 0
        restarted_call_completed.set()
        manager._stop_event.set()
        return 1

    monkeypatch.setattr(analysis_runtime, "run_analysis_queue_once", fake_run_analysis_queue_once)
    monkeypatch.setattr(
        analysis_runtime,
        "get_settings",
        lambda: SimpleNamespace(analysis_job_lease_seconds=6.3),
    )

    manager.start()
    try:
        assert first_call_completed.wait(timeout=2.0)
        manager.stop()
        manager.start()

        assert restarted_call_completed.wait(timeout=1.0)
    finally:
        manager.stop()

    assert call_count >= 2


def test_analysis_runtime_stop_then_start_during_backoff_wait_restarts_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = analysis_runtime.AnalysisRuntimeManager()
    first_failure_seen = threading.Event()
    restarted_call_completed = threading.Event()
    call_count = 0

    def fake_run_analysis_queue_once(*, worker_id: str) -> int:
        nonlocal call_count
        assert worker_id == "phase8-runtime-worker"
        call_count += 1
        if call_count == 1:
            first_failure_seen.set()
            raise RuntimeError("simulated worker crash")
        restarted_call_completed.set()
        manager._stop_event.set()
        return 1

    monkeypatch.setattr(analysis_runtime, "run_analysis_queue_once", fake_run_analysis_queue_once)
    monkeypatch.setattr(
        analysis_runtime,
        "get_settings",
        lambda: SimpleNamespace(analysis_job_lease_seconds=6.3),
    )

    manager.start()
    try:
        assert first_failure_seen.wait(timeout=2.0)
        manager.stop()
        manager.start()

        assert restarted_call_completed.wait(timeout=1.0)
    finally:
        manager.stop()

    assert call_count >= 2


def test_analysis_runtime_stop_returns_promptly_for_inflight_worker_and_allows_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = analysis_runtime.AnalysisRuntimeManager()
    first_call_entered = threading.Event()
    release_first_call = threading.Event()
    stop_completed = threading.Event()
    restarted_call_completed = threading.Event()
    stop_durations: list[float] = []
    call_count = 0
    first_thread: threading.Thread | None = None
    stop_thread: threading.Thread | None = None

    def fake_run_analysis_queue_once(*, worker_id: str) -> int:
        nonlocal call_count
        assert worker_id == "phase8-runtime-worker"
        call_count += 1
        if call_count == 1:
            first_call_entered.set()
            assert release_first_call.wait(timeout=5.0)
            return 0
        restarted_call_completed.set()
        manager._stop_event.set()
        return 1

    def call_stop() -> None:
        started_at = time.perf_counter()
        manager.stop()
        stop_durations.append(time.perf_counter() - started_at)
        stop_completed.set()

    monkeypatch.setattr(analysis_runtime, "run_analysis_queue_once", fake_run_analysis_queue_once)
    monkeypatch.setattr(
        analysis_runtime,
        "get_settings",
        lambda: SimpleNamespace(analysis_job_lease_seconds=6.3),
    )

    manager.start()
    try:
        assert first_call_entered.wait(timeout=2.0)
        first_thread = manager._thread
        assert first_thread is not None

        stop_thread = threading.Thread(target=call_stop, name="test-analysis-runtime-stop")
        stop_thread.start()

        assert stop_completed.wait(timeout=0.5)
        assert stop_durations[0] < 0.5
        assert manager._thread is None
        assert first_thread.is_alive()

        manager.start()
        second_thread = manager._thread
        assert second_thread is not None
        assert second_thread is not first_thread
        assert restarted_call_completed.wait(timeout=1.0)
    finally:
        release_first_call.set()
        if stop_thread is not None:
            stop_thread.join(timeout=1.0)
        if first_thread is not None:
            first_thread.join(timeout=1.0)
        manager.stop()

    assert call_count >= 2


def test_history_media_materialization_uses_resolved_stream_session_for_cache_and_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    client, _headers, camera_id, stream_session_id, _camera_ids = build_operator_client(monkeypatch, tmp_path)
    seed_history_window(client, tmp_path, camera_id=camera_id, stream_session_id=stream_session_id)

    provider = HistorySegmentHlsProvider()
    provider._state_cache.clear()

    with SessionLocal() as session:
        camera = session.get(Camera, camera_id)
        assert camera is not None
        state = provider.materialize_window(
            session,
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=None,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )
        cache_key = provider._window_cache_key(
            camera_id=camera_id,
            camera_slug=camera.slug,
            stream_session_id=state.stream_session_id,
            window_start=HISTORY_CLIP_READY_START,
            window_end=HISTORY_CLIP_READY_END,
        )

    assert state.stream_session_id == stream_session_id
    assert state.stream_root.parent.name == str(stream_session_id)
    assert cache_key in provider._state_cache


def test_runner_uses_isolated_workspace_per_analysis_run_and_cleans_extracted_frames(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=901)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    extracted_frame_roots: list[Path] = []

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="0.000000\n", stderr="")
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            extracted_frame_roots.append(frames_root)
            frames_root.mkdir(parents=True, exist_ok=True)
            (frames_root / "000001.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            labels_dir = run_root / "offline-reanalysis" / "labels"
            labels_dir.mkdir(parents=True, exist_ok=True)
            (labels_dir / "result.txt").write_text("1,1,10,20,30,40,0.95,0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setattr(
        analysis_runner,
        "_resolve_effective_covered_media_start",
        lambda **_kwargs: HISTORY_BASE,
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    camera_root = tmp_path / "analysis-jobs" / "77" / "5"
    camera_root.mkdir(parents=True, exist_ok=True)
    sentinel = camera_root / "do-not-delete.txt"
    sentinel.write_text("keep", encoding="utf-8")

    with SessionLocal() as session:
        analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=5,
            camera_slug="demo-05",
            stream_session_id=None,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(seconds=1),
            target_result_version_id=77,
            analysis_job_run_id=101,
        )
        analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=5,
            camera_slug="demo-05",
            stream_session_id=None,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(seconds=1),
            target_result_version_id=77,
            analysis_job_run_id=102,
        )

    assert sentinel.exists()
    assert extracted_frame_roots == [
        camera_root / "run-101" / "frames",
        camera_root / "run-102" / "frames",
    ]
    assert extracted_frame_roots[0] != extracted_frame_roots[1]
    assert not any(camera_root.rglob("*.jpg"))
    assert not any(path.name == "frames" for path in camera_root.rglob("*"))


def test_runner_parses_all_tracking_label_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=111)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    def fake_subprocess_run(args, **_kwargs):
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout="0.000000\n0.040000\n",
                stderr="",
            )
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            frames_root.mkdir(parents=True, exist_ok=True)
            for frame_index in range(1, 3):
                (frames_root / f"{frame_index:06d}.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            run_root = Path(command[command.index("--project") + 1])
            labels_dir = run_root / "offline-reanalysis" / "labels"
            labels_dir.mkdir(parents=True, exist_ok=True)
            (labels_dir / "part-1.txt").write_text("1,41,10,20,30,40,0.95,0\n", encoding="utf-8")
            (labels_dir / "part-2.txt").write_text("2,42,11,21,31,41,0.96,0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setattr(
        analysis_runner,
        "_resolve_effective_covered_media_start",
        lambda **_kwargs: HISTORY_BASE,
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        batches = analysis_runner.run_offline_reanalysis_job(
            db=session,
            camera_id=8,
            camera_slug="demo-08",
            stream_session_id=None,
            window_start=HISTORY_BASE,
            window_end=HISTORY_BASE + timedelta(milliseconds=80),
            target_result_version_id=501,
        )

    assert [frame.tracks[0]["track_id"] if frame.tracks else None for frame in batches[0].frames] == [41, 42]


def test_runner_tracker_failure_reports_truncated_stdout_stderr_context(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tracker_config = tmp_path / "tracker.yaml"
    tracker_config.write_text("track_thresh: 0.5\n", encoding="utf-8")
    playlist_path = tmp_path / "index.m3u8"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")

    extracted_frames_root: Path | None = None

    class FakeHistoryProvider:
        def materialize_window(self, *_args, **_kwargs):
            return SimpleNamespace(stream_session_id=333)

        def resolve_asset_path(self, *_args, **_kwargs):
            return playlist_path

    def fake_subprocess_run(args, **_kwargs):
        nonlocal extracted_frames_root
        command = [str(token) for token in args]
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="0.000000\n", stderr="")
        if command[0] == "ffmpeg":
            frames_root = Path(command[-1]).parent
            extracted_frames_root = frames_root
            frames_root.mkdir(parents=True, exist_ok=True)
            (frames_root / "000001.jpg").write_bytes(b"jpeg")
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if command[:5] == ["uv", "run", "python", "-m", "boxmot.engine.cli"]:
            raise subprocess.CalledProcessError(
                returncode=72,
                cmd=args,
                output="stdout-context " * 30,
                stderr="stderr-context " * 30,
            )
        raise AssertionError(f"Unexpected subprocess command: {command}")

    monkeypatch.setattr(analysis_runner, "get_history_media_provider", lambda: FakeHistoryProvider())
    monkeypatch.setattr(
        analysis_runner,
        "get_settings",
        lambda: SimpleNamespace(analysis_jobs_root=tmp_path / "analysis-jobs"),
    )
    monkeypatch.setattr(
        analysis_runner,
        "_resolve_effective_covered_media_start",
        lambda **_kwargs: HISTORY_BASE,
    )
    monkeypatch.setitem(analysis_runner.PHASE_ONE_TRACKING_BASELINE, "tracker_config", str(tracker_config))
    monkeypatch.setattr(analysis_runner.subprocess, "run", fake_subprocess_run)

    with SessionLocal() as session:
        with pytest.raises(analysis_runner.TrackerExecutionError) as raised:
            analysis_runner.run_offline_reanalysis_job(
                db=session,
                camera_id=9,
                camera_slug="demo-09",
                stream_session_id=None,
                window_start=HISTORY_BASE,
                window_end=HISTORY_BASE + timedelta(milliseconds=40),
                target_result_version_id=888,
                analysis_job_run_id=14,
            )

    message = str(raised.value)
    assert "BoxMOT tracking failed with exit code 72" in message
    assert extracted_frames_root is not None
    assert not extracted_frames_root.exists()
    assert "stderr-context" in message
    assert "stdout-context" in message
