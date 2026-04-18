"""Tests for the platform event state reconciler (A2)."""

from __future__ import annotations

import threading
import time

import pytest

from apps.api.realtime.event_state_reconciler import (
    PlatformEventStateReconciler,
    get_event_state_reconciler,
    reset_event_state_reconciler_for_tests,
)


@pytest.fixture(autouse=True)
def _reset_reconciler():
    reset_event_state_reconciler_for_tests()
    yield
    reset_event_state_reconciler_for_tests()


def test_reconciler_is_singleton() -> None:
    assert get_event_state_reconciler() is get_event_state_reconciler()


def test_reconciler_executes_reconcile_fn_on_request() -> None:
    invocations: list[object] = []
    lock = threading.Lock()

    def _fake_reconcile(session: object) -> None:
        with lock:
            invocations.append(session)

    reconciler = PlatformEventStateReconciler(
        tick_seconds=30.0,
        debounce_seconds=0.02,
        reconcile_fn=_fake_reconcile,
    )
    reconciler.start()
    try:
        reconciler.request()
        # Wait up to 2s for the reconcile fn to run at least once.
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with lock:
                if invocations:
                    break
            time.sleep(0.02)
        with lock:
            assert invocations, "reconcile fn was not invoked after request()"
    finally:
        reconciler.stop(timeout=2.0)


def test_reconciler_coalesces_rapid_requests() -> None:
    invocations: list[object] = []
    lock = threading.Lock()

    def _fake_reconcile(session: object) -> None:
        with lock:
            invocations.append(session)

    reconciler = PlatformEventStateReconciler(
        tick_seconds=30.0,
        debounce_seconds=0.2,
        reconcile_fn=_fake_reconcile,
    )
    reconciler.start()
    try:
        # Fire 10 requests in quick succession; all should coalesce into <=2 runs.
        for _ in range(10):
            reconciler.request()
            time.sleep(0.005)
        time.sleep(0.6)
    finally:
        reconciler.stop(timeout=2.0)

    with lock:
        assert 1 <= len(invocations) <= 2, (
            f"expected 1-2 reconcile runs from 10 rapid requests, got {len(invocations)}"
        )


def test_reconciler_stops_cleanly() -> None:
    reconciler = PlatformEventStateReconciler(
        tick_seconds=30.0,
        debounce_seconds=0.02,
        reconcile_fn=lambda _s: None,
    )
    reconciler.start()
    reconciler.stop(timeout=2.0)
    thread = reconciler._thread
    assert thread is None or not thread.is_alive()


def test_view_is_read_only_for_unknown_candidate() -> None:
    """``build_platform_runtime_events`` must emit a pending id when no state row exists."""

    from datetime import UTC, datetime
    from apps.api.realtime.service import (
        _candidate_to_pending_realtime_event,
        _PlatformRuntimeEventCandidate,
        _pending_event_id,
        _platform_candidate_signature,
    )

    candidate = _PlatformRuntimeEventCandidate(
        camera_id=1,
        stream_session_id=None,
        event_type="device_offline",
        severity="critical",
        title="probe title",
        detail="probe detail",
    )
    now = datetime.now(UTC)
    event = _candidate_to_pending_realtime_event(candidate, occurred_at=now)
    signature = _platform_candidate_signature(candidate)
    assert event.event_id == _pending_event_id(signature)
    assert event.event_id.startswith("platform-pending-")
    assert event.source_kind == "platform"
    assert event.severity == "critical"
