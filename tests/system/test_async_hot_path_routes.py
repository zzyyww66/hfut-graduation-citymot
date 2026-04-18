"""Smoke tests for async-ification of realtime / history / system hot paths (A1)."""

from __future__ import annotations

import inspect


def test_anyio_thread_limit_constant() -> None:
    """Lifespan must bump the anyio threadpool limit for 14-camera workloads."""

    from apps.api.main import ANYIO_WORKER_THREAD_LIMIT

    assert ANYIO_WORKER_THREAD_LIMIT >= 128


def test_hot_path_routes_are_async() -> None:
    """Endpoints driving the 14-camera demo must be coroutine handlers."""

    from apps.api.main import app

    hot_paths = {
        "/api/v1/realtime/dashboard",
        "/api/v1/realtime/focus",
        "/api/v1/realtime/cameras/{camera_id}/overlay",
        "/api/v1/realtime/media/cameras/{camera_id}/{profile}/index.m3u8",
        "/api/v1/realtime/media/cameras/{camera_id}/{profile}/{asset_name}",
        "/api/v1/history/workspace",
        "/api/v1/history/cameras/{camera_id}/overlay",
        "/api/v1/history/media/cameras/{camera_id}/{profile}/index.m3u8",
        "/api/v1/history/media/cameras/{camera_id}/{profile}/{asset_name}",
        "/api/v1/history/exports/{export_job_id}/asset",
        "/api/v1/demo/cameras/{camera_id}/overlay",
        "/api/v1/demo/videos/{camera_slug}.mp4",
        "/api/v1/results/cameras/{camera_id}/overlay",
        "/api/v1/results/cameras/{camera_id}/coverage",
    }

    found_paths = set()
    for route in app.routes:
        path = getattr(route, "path", None)
        if path in hot_paths:
            found_paths.add(path)
            endpoint = route.endpoint
            assert inspect.iscoroutinefunction(endpoint), (
                f"Expected {path} to be an async handler, got sync {endpoint.__name__}"
            )

    missing = hot_paths - found_paths
    assert not missing, f"hot paths not registered: {missing}"


def test_cold_crud_routes_stay_sync() -> None:
    """Non-hot CRUD paths should remain sync to avoid unnecessary churn."""

    from apps.api.main import app

    cold_paths = {
        "/api/v1/auth/login",
        "/api/v1/devices/cameras",
        "/api/v1/recordings",
    }
    for route in app.routes:
        path = getattr(route, "path", None)
        if path in cold_paths:
            endpoint = route.endpoint
            assert not inspect.iscoroutinefunction(endpoint), (
                f"{path} should stay sync; got async {endpoint.__name__}"
            )
