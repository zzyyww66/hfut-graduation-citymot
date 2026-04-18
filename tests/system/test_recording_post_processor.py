"""Tests for the recording post-processor and playback fast path (A10)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from apps.api.db.models import RecordingSegment
from apps.api.recordings import post_processor as post_processor_module
from apps.api.recordings.post_processor import (
    RecordingPostProcessor,
    get_recording_post_processor,
    link_precomputed_transport,
    precomputed_transport_path,
    reset_recording_post_processor_for_tests,
)


@pytest.fixture(autouse=True)
def _reset_singleton() -> None:
    reset_recording_post_processor_for_tests()
    yield
    reset_recording_post_processor_for_tests()


def test_recording_segment_model_exposes_hls_precomputed_at() -> None:
    columns = {column.name for column in RecordingSegment.__table__.columns}
    assert "hls_precomputed_at" in columns


def test_precomputed_transport_path_is_profile_keyed(tmp_path: Path) -> None:
    assert precomputed_transport_path(tmp_path, width=480, height=270).name == "hls-480x270.ts"
    assert precomputed_transport_path(tmp_path, width=1280, height=720).name == "hls-1280x720.ts"


def test_get_recording_post_processor_is_singleton() -> None:
    assert get_recording_post_processor() is get_recording_post_processor()


def test_link_precomputed_transport_hard_links_when_possible(tmp_path: Path) -> None:
    source = tmp_path / "hls-480x270.ts"
    source.write_bytes(b"payload")
    target = tmp_path / "out" / "segment-0000.ts"

    assert link_precomputed_transport(source=source, target=target) is True
    assert target.read_bytes() == b"payload"


def test_link_precomputed_transport_returns_false_for_missing_source(tmp_path: Path) -> None:
    target = tmp_path / "does-not-matter.ts"
    assert link_precomputed_transport(source=tmp_path / "missing.ts", target=target) is False
    assert not target.exists()


def test_submit_drops_oldest_when_queue_full() -> None:
    processor = RecordingPostProcessor(queue_size=2, executor=MagicMock())
    # Dispatcher not running so enqueue sits in the queue.
    processor.submit(1)
    processor.submit(2)
    processor.submit(3)

    items = []
    while not processor._queue.empty():
        items.append(processor._queue.get_nowait())
    assert items[-1] == 3
    assert len(items) == 2


def test_process_segment_marks_precomputed_on_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    processor = RecordingPostProcessor(
        profile_dimensions=((480, 270),),
        queue_size=4,
        executor=MagicMock(),
    )

    segment_dir = tmp_path / "segment-0000"
    segment_dir.mkdir()
    (segment_dir / "frame-000000.jpg").write_bytes(b"fake")

    segment_row = SimpleNamespace(
        id=42,
        status="finalized",
        hls_precomputed_at=None,
        local_path=str(segment_dir),
        fps=4.0,
        frame_count=1,
    )

    class _FakeSession:
        def __init__(self) -> None:
            self._executed: list[object] = []

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def get(self, model, ident):
            if model is RecordingSegment and ident == 42:
                return segment_row
            return None

        def execute(self, statement):
            self._executed.append(statement)
            return None

        def commit(self):
            segment_row.hls_precomputed_at = datetime.now(UTC)

    monkeypatch.setattr(post_processor_module, "SessionLocal", lambda: _FakeSession())

    run_bounded_calls: list[tuple[str, float]] = []

    def _fake_run_bounded(command, *, kind, timeout):
        run_bounded_calls.append((kind, timeout))
        # Produce the expected output file so we look successful.
        output_path = Path(command[-1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"fake-ts")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(post_processor_module, "run_bounded", _fake_run_bounded)

    returned = processor._process_segment(42)

    assert returned == 42
    assert run_bounded_calls == [("ffmpeg", post_processor_module.DEFAULT_TIMEOUT_SECONDS)]
    assert (segment_dir / "hls-480x270.ts").exists()
    assert segment_row.hls_precomputed_at is not None


def test_process_segment_skips_when_precomputed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    processor = RecordingPostProcessor(profile_dimensions=((480, 270),), queue_size=4, executor=MagicMock())

    segment_row = SimpleNamespace(
        id=9,
        status="finalized",
        hls_precomputed_at=datetime.now(UTC),
        local_path=str(tmp_path),
        fps=4.0,
        frame_count=1,
    )

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def get(self, model, ident):
            return segment_row if ident == 9 else None

        def execute(self, statement):
            raise AssertionError("no DB mutation expected when precomputed")

        def commit(self):
            raise AssertionError("no commit expected when precomputed")

    monkeypatch.setattr(post_processor_module, "SessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(
        post_processor_module,
        "run_bounded",
        lambda *a, **kw: pytest.fail("ffmpeg must not run for precomputed segments"),
    )

    processor._process_segment(9)


def test_process_segment_skips_unfinalized(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    processor = RecordingPostProcessor(profile_dimensions=((480, 270),), queue_size=4, executor=MagicMock())

    segment_row = SimpleNamespace(
        id=11,
        status="recording",
        hls_precomputed_at=None,
        local_path=str(tmp_path),
        fps=4.0,
        frame_count=1,
    )

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def get(self, model, ident):
            return segment_row if ident == 11 else None

        def execute(self, _statement):
            raise AssertionError("no DB mutation expected")

        def commit(self):
            raise AssertionError("no commit expected")

    monkeypatch.setattr(post_processor_module, "SessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(
        post_processor_module,
        "run_bounded",
        lambda *a, **kw: pytest.fail("ffmpeg must not run for unfinalized segments"),
    )

    processor._process_segment(11)


def test_recorder_enqueues_finalized_segments(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorder finalize path must notify the post-processor."""

    from apps.api.recordings import recorder as recorder_module

    submitted: list[int] = []

    class _FakeProcessor:
        def submit(self, segment_id: int) -> bool:
            submitted.append(segment_id)
            return True

    monkeypatch.setattr(
        recorder_module,
        "get_settings",
        lambda: SimpleNamespace(recording_post_processor_enabled=True),
    )
    with patch(
        "apps.api.recordings.post_processor.get_recording_post_processor",
        return_value=_FakeProcessor(),
    ):
        recorder_module._notify_post_processor(123)

    assert submitted == [123]


def test_recorder_skips_enqueue_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from apps.api.recordings import recorder as recorder_module

    def _fail_get_processor():
        raise AssertionError("post-processor should not be instantiated when disabled")

    monkeypatch.setattr(
        recorder_module,
        "get_settings",
        lambda: SimpleNamespace(recording_post_processor_enabled=False),
    )
    with patch(
        "apps.api.recordings.post_processor.get_recording_post_processor",
        side_effect=_fail_get_processor,
    ):
        recorder_module._notify_post_processor(42)


def test_process_segment_drops_invalid_ffmpeg_output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    processor = RecordingPostProcessor(profile_dimensions=((480, 270),), queue_size=4, executor=MagicMock())

    segment_dir = tmp_path / "segment-0001"
    segment_dir.mkdir()
    (segment_dir / "frame-000000.jpg").write_bytes(b"fake")

    segment_row = SimpleNamespace(
        id=55,
        status="finalized",
        hls_precomputed_at=None,
        local_path=str(segment_dir),
        fps=4.0,
        frame_count=1,
    )

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def get(self, model, ident):
            return segment_row if ident == 55 else None

        def execute(self, _statement):
            raise AssertionError("no DB mutation expected on failure")

        def commit(self):
            raise AssertionError("no commit expected on failure")

    monkeypatch.setattr(post_processor_module, "SessionLocal", lambda: _FakeSession())

    def _fake_run_bounded(command, *, kind, timeout):
        # Simulate ffmpeg failure; the helper should clean up any partial file.
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"partial")
        return SimpleNamespace(returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr(post_processor_module, "run_bounded", _fake_run_bounded)

    processor._process_segment(55)
    assert not (segment_dir / "hls-480x270.ts").exists()


def test_post_processor_start_stop_is_idempotent() -> None:
    processor = get_recording_post_processor()
    processor.start()
    processor.start()
    processor.stop(timeout=2.0)
    processor.stop(timeout=2.0)


def test_main_lifespan_references_post_processor() -> None:
    import inspect

    from apps.api import main as app_main

    source = inspect.getsource(app_main.app_lifespan)
    assert "recording_post_processor_enabled" in source
    assert "get_recording_post_processor" in source


def test_settings_expose_post_processor_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    from apps.api.settings import Settings, get_settings

    get_settings.cache_clear()
    try:
        monkeypatch.delenv("CITYMOT_RECORDING_POST_PROCESSOR_ENABLED", raising=False)
        settings = Settings(_env_file=None)
        assert settings.recording_post_processor_enabled is True
        assert settings.recording_post_processor_queue_size == 100
    finally:
        get_settings.cache_clear()


def test_ensure_transport_segment_uses_fast_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The history/realtime media pipelines must hard-link precomputed segments."""

    from apps.api.realtime.media import (
        RecordingSegmentHlsProvider,
        _OutputSegment,
        _SourceSegment,
    )

    provider = RecordingSegmentHlsProvider(hls_root=tmp_path / "hls")

    segment_dir = tmp_path / "seg"
    segment_dir.mkdir()
    precomputed = segment_dir / "hls-480x270.ts"
    precomputed.write_bytes(b"ts-payload")

    row = SimpleNamespace(
        id=1,
        camera_id=1,
        stream_session_id=1,
        segment_index=0,
        start_timestamp=datetime.now(UTC),
        end_timestamp=datetime.now(UTC),
        fps=4.0,
        frame_count=4,
        duration_seconds=1.0,
        status="finalized",
        integrity_flag="ok",
        local_path=str(segment_dir),
        hls_precomputed_at=datetime.now(UTC),
    )
    source_segment = _SourceSegment(row=row, directory=segment_dir, metadata={})
    output_segment = _OutputSegment(
        source_segment=source_segment,
        output_name="segment-0000-part-000000.ts",
        sequence_number=0,
        start_frame=0,
        frame_count=4,
        duration_seconds=1.0,
    )

    output_path = tmp_path / "history" / "segment.ts"

    def _forbid_ffmpeg(*_args, **_kwargs):
        raise AssertionError("ffmpeg must not run when a precomputed transport exists")

    monkeypatch.setattr("apps.api.realtime.media.run_bounded", _forbid_ffmpeg)

    provider._ensure_transport_segment(
        output_segment=output_segment,
        output_path=output_path,
        width=480,
        height=270,
    )

    assert output_path.exists()
    assert output_path.read_bytes() == b"ts-payload"


def test_ensure_transport_segment_skips_fast_path_for_partial_range(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from apps.api.realtime.media import (
        RecordingSegmentHlsProvider,
        _OutputSegment,
        _SourceSegment,
    )

    provider = RecordingSegmentHlsProvider(hls_root=tmp_path / "hls")

    segment_dir = tmp_path / "seg"
    segment_dir.mkdir()
    (segment_dir / "hls-480x270.ts").write_bytes(b"ts-payload")
    (segment_dir / "frame-000000.jpg").write_bytes(b"x")

    row = SimpleNamespace(
        id=1,
        camera_id=1,
        stream_session_id=1,
        segment_index=0,
        start_timestamp=datetime.now(UTC),
        end_timestamp=datetime.now(UTC),
        fps=4.0,
        frame_count=4,
        duration_seconds=1.0,
        status="finalized",
        integrity_flag="ok",
        local_path=str(segment_dir),
        hls_precomputed_at=datetime.now(UTC),
    )
    source_segment = _SourceSegment(row=row, directory=segment_dir, metadata={})
    # Partial window: only the last two frames → fast path cannot be used.
    output_segment = _OutputSegment(
        source_segment=source_segment,
        output_name="segment-0000-part-000000.ts",
        sequence_number=0,
        start_frame=2,
        frame_count=2,
        duration_seconds=0.5,
    )

    output_path = tmp_path / "history" / "segment.ts"

    ran: list[bool] = []

    def _fake_ffmpeg(*_args, **_kwargs):
        ran.append(True)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"ffmpeg-output")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("apps.api.realtime.media.run_bounded", _fake_ffmpeg)

    provider._ensure_transport_segment(
        output_segment=output_segment,
        output_path=output_path,
        width=480,
        height=270,
    )

    assert ran, "partial-range windows must fall back to ffmpeg"
    assert output_path.read_bytes() == b"ffmpeg-output"
