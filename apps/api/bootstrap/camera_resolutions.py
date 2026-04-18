"""Startup preloader for camera source-video dimensions (A7).

`results.service._probe_video_resolution_for_camera` used to fork an
ffprobe subprocess on every overlay request for any camera whose
resolution hadn't been cached in-process. With a fresh process that
meant the first request for each of the 14 demo cameras stalled behind
a subprocess round-trip while everything else waited on the same
thread pool.

This bootstrap hook iterates over cameras registered in the demo
manifest and writes ``frame_width`` / ``frame_height`` back to the
``cameras`` row so that request-path overlays can read the dimensions
from the DB instead of shelling out. It is designed to be called from
the HLS preheat daemon (the same place where we already accept ffprobe
overhead at startup) and is a no-op for cameras whose dimensions are
already persisted.
"""

from __future__ import annotations

import logging
from typing import Iterable

from sqlalchemy import select, update

from apps.api.db.models import Camera
from apps.api.db.session import SessionLocal
from apps.api.platform.subprocess import SubprocessTimeoutError, run_bounded
from apps.api.results.package import load_replay_dataset_manifest
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)


def preload_camera_frame_dimensions(
    *,
    camera_slugs: Iterable[str] | None = None,
    ffprobe_timeout_seconds: float = 5.0,
) -> int:
    """Populate ``cameras.frame_width/frame_height`` for demo cameras.

    Returns the number of rows that were updated (i.e. where a probe
    succeeded and the prior DB value was NULL).  Cameras that already
    have persisted dimensions, cameras missing from the demo manifest,
    and ffprobe failures are logged but never raised — the request-path
    fallback in ``_probe_video_resolution_for_camera`` still handles
    them at run time.
    """

    settings = get_settings()
    try:
        manifest = load_replay_dataset_manifest(settings.result_manifest_path)
    except FileNotFoundError:
        LOGGER.info(
            "camera frame dimension preload skipped: manifest %s is missing",
            settings.result_manifest_path,
        )
        return 0
    except Exception:
        LOGGER.warning(
            "camera frame dimension preload skipped: manifest %s failed to load",
            settings.result_manifest_path,
            exc_info=True,
        )
        return 0

    wanted_slugs = set(camera_slugs) if camera_slugs is not None else None
    updates = 0

    with SessionLocal() as session:
        statement = select(Camera.id, Camera.slug, Camera.frame_width, Camera.frame_height)
        if wanted_slugs is not None:
            statement = statement.where(Camera.slug.in_(wanted_slugs))
        rows = session.execute(statement).all()

        for row in rows:
            if row.frame_width is not None and row.frame_height is not None:
                continue
            channel = manifest.channels_by_camera_slug.get(str(row.slug))
            if channel is None or not channel.video_path.is_file():
                continue
            dimensions = _probe_dimensions(channel.video_path, timeout=ffprobe_timeout_seconds)
            if dimensions is None:
                continue
            width, height = dimensions
            session.execute(
                update(Camera)
                .where(Camera.id == row.id)
                .values(frame_width=width, frame_height=height)
            )
            updates += 1
        if updates:
            session.commit()

    LOGGER.info("camera frame dimension preload: populated %d rows", updates)
    return updates


def _probe_dimensions(video_path, *, timeout: float) -> tuple[int, int] | None:
    try:
        result = run_bounded(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                str(video_path),
            ],
            kind="ffprobe",
            timeout=timeout,
        )
    except SubprocessTimeoutError:
        LOGGER.warning("ffprobe timed out while preloading %s", video_path)
        return None
    except Exception:
        LOGGER.warning("ffprobe failed while preloading %s", video_path, exc_info=True)
        return None

    if result.returncode != 0:
        LOGGER.warning(
            "ffprobe returned %s while preloading %s: %s",
            result.returncode,
            video_path,
            (result.stderr or "").strip() or (result.stdout or "").strip(),
        )
        return None

    parts = (result.stdout or "").strip().split(",")
    if len(parts) < 2:
        return None
    try:
        width = int(parts[0])
        height = int(parts[1])
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


__all__ = ["preload_camera_frame_dimensions"]
