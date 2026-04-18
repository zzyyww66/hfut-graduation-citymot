"""Tests for ``apps.api.platform.subprocess.run_bounded``."""

from __future__ import annotations

import subprocess
import threading
import time

import pytest

from apps.api.platform.subprocess import (
    SubprocessTimeoutError,
    reset_kind_state_for_tests,
    run_bounded,
)


@pytest.fixture(autouse=True)
def _reset_state():
    reset_kind_state_for_tests()
    yield
    reset_kind_state_for_tests()


def test_run_bounded_returns_completed_process_for_fast_command() -> None:
    result = run_bounded(["true"], kind="ffprobe", timeout=2.0)
    assert isinstance(result, subprocess.CompletedProcess)
    assert result.returncode == 0


def test_run_bounded_captures_stdout() -> None:
    result = run_bounded(["printf", "hello"], kind="ffprobe", timeout=2.0)
    assert result.stdout == "hello"


def test_run_bounded_raises_on_timeout() -> None:
    with pytest.raises(SubprocessTimeoutError) as excinfo:
        run_bounded(["sleep", "5"], kind="ffprobe", timeout=0.3)
    assert excinfo.value.kind == "ffprobe"
    assert excinfo.value.timeout == pytest.approx(0.3)


def test_run_bounded_rejects_unknown_kind() -> None:
    with pytest.raises(ValueError):
        run_bounded(["true"], kind="unknown", timeout=1.0)  # type: ignore[arg-type]


def test_run_bounded_honours_check_for_nonzero_exit() -> None:
    with pytest.raises(subprocess.CalledProcessError):
        run_bounded(["false"], kind="ffprobe", timeout=1.0, check=True)


def test_run_bounded_semaphore_limits_concurrency(monkeypatch) -> None:
    """Two concurrent sleeps on a kind capped at 1 should serialize."""

    from apps.api.settings import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "subprocess_ffprobe_concurrency", 1)
    reset_kind_state_for_tests()

    finish_order: list[int] = []
    lock = threading.Lock()

    def _runner(index: int) -> None:
        run_bounded(["sleep", "0.3"], kind="ffprobe", timeout=5.0)
        with lock:
            finish_order.append(index)

    started = time.monotonic()
    threads = [threading.Thread(target=_runner, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    elapsed = time.monotonic() - started

    assert len(finish_order) == 2
    # With concurrency=1, two 0.3s sleeps must run serially -> >= 0.55s total.
    assert elapsed >= 0.55
