"""Tests for the demo HLS preheat bootstrap hook (A5)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from apps.api.bootstrap import hls_preheat
from apps.api.realtime.media import RealtimeHlsProfileState, RealtimeHlsSessionState
from apps.api.settings import FIXED_DEMO_CACHE_CAMERA_IDS


def _make_target(slug: str, camera_id: int, stream_session_id: int) -> hls_preheat._PreheatTarget:
    return hls_preheat._PreheatTarget(
        camera_id=camera_id,
        camera_slug=slug,
        stream_session_id=stream_session_id,
    )


def _ready_state(camera_id: int, camera_slug: str, stream_session_id: int) -> RealtimeHlsSessionState:
    return RealtimeHlsSessionState(
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=stream_session_id,
        stream_root=Path("/tmp/hls") / camera_slug / str(stream_session_id),
        profiles={
            "primary": RealtimeHlsProfileState(
                profile="primary",
                status="ready",
                playlist_path=Path("/tmp/index.m3u8"),
                asset_names=("segment-000000.ts",),
                provider_kind="direct_primary",
            )
        },
        latest_segment_end=None,
        error=None,
    )


def _degraded_state(camera_id: int, camera_slug: str) -> RealtimeHlsSessionState:
    return RealtimeHlsSessionState(
        camera_id=camera_id,
        camera_slug=camera_slug,
        stream_session_id=None,
        stream_root=None,
        profiles={
            "primary": RealtimeHlsProfileState(
                profile="primary",
                status="degraded",
                playlist_path=Path("/tmp/missing.m3u8"),
                asset_names=(),
                provider_kind="direct_primary",
                error="source unavailable",
            )
        },
        latest_segment_end=None,
        error="source unavailable",
    )


def test_fixed_demo_camera_ids_cover_fourteen_slots() -> None:
    # preheat relies on the fixed 14 slugs; guard against accidental drift.
    assert len(FIXED_DEMO_CACHE_CAMERA_IDS) == 14


def test_preheat_returns_zero_when_no_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hls_preheat, "_resolve_preheat_targets", lambda slugs: [])
    provider = MagicMock()

    count = hls_preheat.preheat_demo_primary_hls(concurrency=2, provider=provider)

    assert count == 0
    provider.materialize.assert_not_called()


def test_preheat_invokes_provider_for_each_target(monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [
        _make_target("demo-01", camera_id=1, stream_session_id=11),
        _make_target("demo-02", camera_id=2, stream_session_id=22),
    ]
    monkeypatch.setattr(hls_preheat, "_resolve_preheat_targets", lambda slugs: list(targets))

    calls: list[tuple[int, str, int]] = []
    call_lock = threading.Lock()

    class _FakeProvider:
        def materialize(self, db, **kwargs):
            with call_lock:
                calls.append((kwargs["camera_id"], kwargs["camera_slug"], kwargs["stream_session_id"]))
            return _ready_state(
                kwargs["camera_id"], kwargs["camera_slug"], kwargs["stream_session_id"]
            )

    count = hls_preheat.preheat_demo_primary_hls(concurrency=2, provider=_FakeProvider())

    assert count == 2
    assert sorted(calls) == [(1, "demo-01", 11), (2, "demo-02", 22)]


def test_preheat_respects_concurrency_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [_make_target(f"demo-{idx:02d}", camera_id=idx, stream_session_id=idx * 10) for idx in range(1, 7)]
    monkeypatch.setattr(hls_preheat, "_resolve_preheat_targets", lambda slugs: list(targets))

    active = 0
    peak = 0
    guard = threading.Lock()

    class _SlowProvider:
        def materialize(self, db, **kwargs):
            nonlocal active, peak
            with guard:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with guard:
                active -= 1
            return _ready_state(
                kwargs["camera_id"], kwargs["camera_slug"], kwargs["stream_session_id"]
            )

    hls_preheat.preheat_demo_primary_hls(concurrency=2, provider=_SlowProvider())

    assert peak <= 2, f"concurrency cap violated: peak={peak}"


def test_preheat_counts_only_ready_states(monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [
        _make_target("demo-01", camera_id=1, stream_session_id=11),
        _make_target("demo-02", camera_id=2, stream_session_id=22),
    ]
    monkeypatch.setattr(hls_preheat, "_resolve_preheat_targets", lambda slugs: list(targets))

    class _MixedProvider:
        def materialize(self, db, **kwargs):
            if kwargs["camera_slug"] == "demo-01":
                return _ready_state(
                    kwargs["camera_id"], kwargs["camera_slug"], kwargs["stream_session_id"]
                )
            return _degraded_state(kwargs["camera_id"], kwargs["camera_slug"])

    count = hls_preheat.preheat_demo_primary_hls(concurrency=4, provider=_MixedProvider())

    assert count == 1


def test_preheat_swallows_per_target_exceptions(monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [
        _make_target("demo-01", camera_id=1, stream_session_id=11),
        _make_target("demo-02", camera_id=2, stream_session_id=22),
    ]
    monkeypatch.setattr(hls_preheat, "_resolve_preheat_targets", lambda slugs: list(targets))

    class _FlakyProvider:
        def materialize(self, db, **kwargs):
            if kwargs["camera_slug"] == "demo-01":
                raise RuntimeError("ffmpeg boom")
            return _ready_state(
                kwargs["camera_id"], kwargs["camera_slug"], kwargs["stream_session_id"]
            )

    count = hls_preheat.preheat_demo_primary_hls(concurrency=2, provider=_FlakyProvider())

    assert count == 1


def test_direct_primary_provider_serializes_same_key_pregen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two concurrent callers for the same camera/session must not both run ffmpeg."""

    from apps.api.realtime.direct_media import (
        SourceDirectPrimaryHlsProvider,
        _PregenResult,
        _SourceVideoProbe,
    )

    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    provider = SourceDirectPrimaryHlsProvider(hls_root=tmp_path / "hls")

    active = 0
    peak = 0
    run_count = 0
    guard = threading.Lock()
    started = threading.Event()

    def _fake_run(self, *, profile_root, probe):
        nonlocal active, peak, run_count
        with guard:
            active += 1
            peak = max(peak, active)
            run_count += 1
        started.set()
        time.sleep(0.1)
        # Simulate a successful ffmpeg run so the cache double-check in
        # subsequent callers treats the result as reusable.
        profile_root.mkdir(parents=True, exist_ok=True)
        (profile_root / "segment-000000.ts").write_bytes(b"")
        with guard:
            active -= 1
        return _PregenResult(
            profile_root=profile_root,
            segment_count=1,
            segment_seconds=2,
            duration_seconds=2.0,
        )

    monkeypatch.setattr(SourceDirectPrimaryHlsProvider, "_run_full_segmentation", _fake_run)

    probe = _SourceVideoProbe(
        path=Path("/tmp/does-not-matter.mp4"),
        fps=12.0,
        frame_count=24,
        duration_seconds=2.0,
    )

    results: list[_PregenResult] = []

    def _caller() -> None:
        result = provider._ensure_segments_pregenerated(
            camera_slug="demo-01",
            stream_session_id=42,
            probe=probe,
        )
        with guard:
            results.append(result)

    threads = [threading.Thread(target=_caller) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)

    assert started.is_set()
    assert len(results) == 4
    assert peak == 1, f"per-key lock failed: peak concurrent ffmpeg={peak}"
    assert run_count == 1, f"expected a single ffmpeg pregen, got {run_count}"


def test_direct_primary_provider_parallelises_different_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Per-key locks must not block different cameras from pregen'ing in parallel."""

    from apps.api.realtime.direct_media import (
        SourceDirectPrimaryHlsProvider,
        _PregenResult,
        _SourceVideoProbe,
    )

    monkeypatch.setenv("CITYMOT_REALTIME_HLS_ROOT", str(tmp_path / "hls"))
    provider = SourceDirectPrimaryHlsProvider(hls_root=tmp_path / "hls")

    active = 0
    peak = 0
    guard = threading.Lock()

    def _fake_run(self, *, profile_root, probe):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.1)
        with guard:
            active -= 1
        return _PregenResult(
            profile_root=profile_root,
            segment_count=1,
            segment_seconds=2,
            duration_seconds=2.0,
        )

    monkeypatch.setattr(SourceDirectPrimaryHlsProvider, "_run_full_segmentation", _fake_run)

    probe = _SourceVideoProbe(
        path=Path("/tmp/does-not-matter.mp4"),
        fps=12.0,
        frame_count=24,
        duration_seconds=2.0,
    )

    def _caller(slug: str, session_id: int) -> None:
        provider._ensure_segments_pregenerated(
            camera_slug=slug,
            stream_session_id=session_id,
            probe=probe,
        )

    threads = [
        threading.Thread(target=_caller, args=("demo-01", 1)),
        threading.Thread(target=_caller, args=("demo-02", 2)),
        threading.Thread(target=_caller, args=("demo-03", 3)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)

    assert peak >= 2, f"different keys should pregen in parallel; peak={peak}"
