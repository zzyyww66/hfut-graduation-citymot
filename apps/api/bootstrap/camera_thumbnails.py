"""Lazy per-camera JPEG first-frame thumbnails.

The Overview page no longer renders a live ``<video>`` per camera; it
instead shows a static first-frame thumbnail so the grid is identifiable
without burning HLS connections. This helper owns the on-disk cache and
the ffmpeg extraction that backs the thumbnail route.

The source path is resolved preferring the replay manifest (same path
that ``apps.api.bootstrap.camera_resolutions`` uses), with a fallback to
the most recent ``StreamSession.normalized_source.resolved_uri`` so the
endpoint keeps working for cameras whose sources live outside the demo
dataset. ffmpeg runs under the shared A6 ``run_bounded`` gate so the
thumbnail path cannot bloom past the same ffmpeg concurrency cap that
the HLS pipeline uses.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Optional

from sqlalchemy import desc, select

from apps.api.db.models import Camera, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.platform.subprocess import SubprocessTimeoutError, run_bounded
from apps.api.results.package import load_replay_dataset_manifest
from apps.api.settings import get_settings

LOGGER = logging.getLogger(__name__)

THUMBNAIL_TIMEOUT_SECONDS = 10.0
THUMBNAIL_SCALE_WIDTH = 480

_generation_lock = threading.Lock()
_per_slug_locks: dict[str, threading.Lock] = {}


def _cache_path_for(slug: str) -> Path:
    return Path("runtime") / "thumbnails" / f"{slug}.jpg"


def _resolve_source_video(slug: str) -> Optional[Path]:
    settings = get_settings()
    try:
        manifest = load_replay_dataset_manifest(settings.result_manifest_path)
        channel = manifest.channels_by_camera_slug.get(slug)
        if channel is not None and channel.video_path.is_file():
            return channel.video_path
    except Exception:
        LOGGER.debug(
            "Thumbnail source: manifest lookup failed for %s", slug, exc_info=True
        )

    try:
        with SessionLocal() as session:
            camera = session.scalar(select(Camera).where(Camera.slug == slug))
            if camera is None:
                return None
            stream_session = session.scalar(
                select(StreamSession)
                .where(StreamSession.camera_id == camera.id)
                .order_by(desc(StreamSession.id))
            )
            if stream_session is None:
                return None
            normalized = stream_session.normalized_source or {}
            resolved_uri = normalized.get("resolved_uri")
            if not isinstance(resolved_uri, str) or not resolved_uri.strip():
                return None
            candidate = Path(resolved_uri).expanduser().resolve(strict=False)
            if candidate.is_file():
                return candidate
    except Exception:
        LOGGER.debug(
            "Thumbnail source: stream-session fallback failed for %s",
            slug,
            exc_info=True,
        )
    return None


def ensure_camera_thumbnail(slug: str) -> Optional[Path]:
    """Return the on-disk path to a cached JPEG thumbnail for ``slug``.

    Returns ``None`` when the source video is missing or ffmpeg fails.
    Callers are expected to map that to an HTTP 404/503.
    """

    cache_path = _cache_path_for(slug)
    if cache_path.is_file() and cache_path.stat().st_size > 0:
        return cache_path

    with _generation_lock:
        key_lock = _per_slug_locks.setdefault(slug, threading.Lock())

    with key_lock:
        # Re-check after acquiring per-slug lock — another caller may have
        # generated the thumbnail while we were waiting.
        if cache_path.is_file() and cache_path.stat().st_size > 0:
            return cache_path

        source_path = _resolve_source_video(slug)
        if source_path is None:
            LOGGER.info("thumbnail: no source video for camera %s", slug)
            return None

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            result = run_bounded(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-ss",
                    "0.5",
                    "-i",
                    str(source_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale={THUMBNAIL_SCALE_WIDTH}:-2",
                    "-q:v",
                    "4",
                    str(cache_path),
                ],
                kind="ffmpeg",
                timeout=THUMBNAIL_TIMEOUT_SECONDS,
            )
        except SubprocessTimeoutError:
            LOGGER.warning("thumbnail: ffmpeg timed out for camera %s", slug)
            _safe_unlink(cache_path)
            return None
        except Exception:
            LOGGER.warning(
                "thumbnail: ffmpeg failed for camera %s", slug, exc_info=True
            )
            _safe_unlink(cache_path)
            return None

        if result.returncode != 0:
            LOGGER.warning(
                "thumbnail: ffmpeg exited %s for camera %s (%s)",
                result.returncode,
                slug,
                (result.stderr or "").strip() or (result.stdout or "").strip(),
            )
            _safe_unlink(cache_path)
            return None

        if not cache_path.is_file() or cache_path.stat().st_size == 0:
            LOGGER.warning("thumbnail: ffmpeg produced empty file for camera %s", slug)
            _safe_unlink(cache_path)
            return None

        return cache_path


def _safe_unlink(path: Path) -> None:
    try:
        if path.exists():
            os.unlink(path)
    except OSError:
        pass


__all__ = ["ensure_camera_thumbnail"]
