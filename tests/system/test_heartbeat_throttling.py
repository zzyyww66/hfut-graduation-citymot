"""Tests for heartbeat persist throttling (A4)."""

from __future__ import annotations

from datetime import timedelta


def test_heartbeat_interval_reads_persist_setting(monkeypatch) -> None:
    """``_running_heartbeat_interval`` must read the new 5s setting."""

    from apps.api.devices.runtime import _SessionWorker

    class _StubDescriptor:
        heartbeat_persist_interval_seconds = 5.0

    worker_self = type("S", (), {"descriptor": _StubDescriptor()})()
    interval = _SessionWorker._running_heartbeat_interval(worker_self)  # type: ignore[arg-type]
    assert interval == timedelta(seconds=5.0)


def test_heartbeat_interval_respects_minimum_floor() -> None:
    from apps.api.devices.runtime import _SessionWorker

    class _StubDescriptor:
        heartbeat_persist_interval_seconds = 0.0

    worker_self = type("S", (), {"descriptor": _StubDescriptor()})()
    interval = _SessionWorker._running_heartbeat_interval(worker_self)  # type: ignore[arg-type]
    assert interval.total_seconds() >= 0.05


def test_settings_exposes_heartbeat_persist_knob() -> None:
    from apps.api.settings import Settings

    defaults = Settings()
    assert defaults.stream_heartbeat_persist_interval_seconds == 5.0
