"""Guard rails for the process-wide shared engine (A3)."""

from __future__ import annotations

from pathlib import Path

from apps.api.db.session import SessionLocal, get_default_engine


def test_get_default_engine_returns_sessionlocal_bind() -> None:
    engine = get_default_engine()
    assert engine is SessionLocal.kw["bind"]


def test_repeated_calls_return_identical_engine() -> None:
    assert get_default_engine() is get_default_engine()


def test_devices_runtime_no_longer_builds_per_worker_engines() -> None:
    """Regression guard: ``_SessionWorker`` must use the shared engine."""

    source = Path("apps/api/devices/runtime.py").read_text()
    assert "build_engine" not in source, (
        "devices/runtime.py must not import or call build_engine; each worker "
        "should share the process-wide engine via get_default_engine()."
    )
    assert "get_default_engine" in source


def test_recordings_service_no_longer_builds_engine_per_call() -> None:
    """Regression guard: recording helpers must reuse ``SessionLocal``."""

    source = Path("apps/api/recordings/service.py").read_text()
    assert "build_engine" not in source, (
        "recordings/service.py must not call build_engine per request; it "
        "has to reuse the process-wide SessionLocal-bound engine."
    )
    assert "engine.dispose" not in source
