from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import cv2

from apps.api.platform.subprocess import SubprocessTimeoutError, run_bounded
from apps.api.results.package import (
    ReplayChannelManifest,
    ReplayDatasetManifestError,
    load_replay_dataset_manifest,
    resolve_result_frame_timestamp_ms,
)


def probe_replay_video_codec_metadata(video_path: Path) -> dict[str, str | None] | None:
    """Return codec-level metadata when ffprobe is available for the source video."""

    try:
        completed = run_bounded(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name,profile",
                "-of",
                "json",
                str(video_path),
            ],
            kind="ffprobe",
        )
    except (OSError, SubprocessTimeoutError):
        return None

    if completed.returncode != 0:
        return None

    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return None

    raw_streams = payload.get("streams")
    if not isinstance(raw_streams, list) or not raw_streams:
        return None

    stream = raw_streams[0]
    if not isinstance(stream, dict):
        return None

    codec_name = stream.get("codec_name")
    profile = stream.get("profile")
    if not isinstance(codec_name, str):
        codec_name = None
    if not isinstance(profile, str):
        profile = None
    if codec_name is None and profile is None:
        return None

    return {
        "codec_name": codec_name,
        "profile": profile,
    }


def probe_replay_video(video_path: Path) -> dict[str, float | int | str | None] | None:
    """Return lightweight replay video metadata when the source can be probed."""

    capture = cv2.VideoCapture(str(video_path))
    try:
        if not capture.isOpened():
            return None

        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(round(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0))
        height = int(round(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0))
    finally:
        capture.release()

    if not math.isfinite(fps) or fps <= 0 or frame_count <= 0 or width <= 0 or height <= 0:
        return None

    duration_seconds = frame_count / fps
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        return None

    metadata: dict[str, float | int | str | None] = {
        "fps": round(fps, 6),
        "frame_count": frame_count,
        "duration_seconds": round(duration_seconds, 6),
        "width": width,
        "height": height,
    }
    codec_metadata = probe_replay_video_codec_metadata(video_path)
    if codec_metadata is not None:
        metadata.update(codec_metadata)
    return metadata


def probe_result_jsonl_parse(channel: ReplayChannelManifest) -> dict[str, str | None]:
    """Describe whether the channel JSONL exists and whether it parses like runtime ingestion expects."""

    try:
        raw_lines = channel.result_path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {
            "result_jsonl_parse_status": "missing",
            "result_jsonl_parse_error": None,
        }
    except OSError as error:
        return {
            "result_jsonl_parse_status": "invalid",
            "result_jsonl_parse_error": f"Unable to read result JSONL {channel.result_path}: {error}",
        }

    previous_timestamp_ms: int | None = None
    for line_number, line in enumerate(raw_lines, start=1):
        if not line.strip():
            continue
        try:
            raw_record = json.loads(line)
        except json.JSONDecodeError as error:
            return {
                "result_jsonl_parse_status": "invalid",
                "result_jsonl_parse_error": (
                    f"Malformed JSONL in {channel.result_path} line {line_number}: {error}"
                ),
            }

        if not isinstance(raw_record, dict):
            return {
                "result_jsonl_parse_status": "invalid",
                "result_jsonl_parse_error": (
                    f"Result record in {channel.result_path} line {line_number} must be an object"
                ),
            }

        try:
            frame_timestamp_ms = resolve_result_frame_timestamp_ms(raw_record, channel)
            if previous_timestamp_ms is not None and frame_timestamp_ms < previous_timestamp_ms:
                raise ReplayDatasetManifestError(
                    f"Out of order frame_timestamp_ms in {channel.result_path} line {line_number}: "
                    f"{frame_timestamp_ms} < {previous_timestamp_ms}"
                )
            int(raw_record["frame_index"])
            list(raw_record.get("detections", []))
            list(raw_record.get("tracks", []))
            list(raw_record.get("track_points", []))
            list(raw_record.get("events", []))
        except (KeyError, TypeError, ValueError, ReplayDatasetManifestError) as error:
            return {
                "result_jsonl_parse_status": "invalid",
                "result_jsonl_parse_error": (
                    f"Invalid result record in {channel.result_path} line {line_number}: {error}"
                ),
            }

        previous_timestamp_ms = frame_timestamp_ms

    return {
        "result_jsonl_parse_status": "ok",
        "result_jsonl_parse_error": None,
    }


def _build_channel_health(channel: ReplayChannelManifest) -> dict[str, Any]:
    result_jsonl_exists = channel.result_path.is_file()
    return {
        "camera_slug": channel.camera_slug,
        "video_path": str(channel.video_path),
        "result_path": str(channel.result_path),
        "result_source_kind": "replay_dataset",
        "result_jsonl_exists": result_jsonl_exists,
        **probe_result_jsonl_parse(channel),
        "video_probe": probe_replay_video(channel.video_path),
    }


def build_demo_dataset_health(manifest_path: Path) -> dict[str, Any]:
    """Describe the active replay dataset rooted at the configured manifest path."""

    manifest = load_replay_dataset_manifest(manifest_path)
    channels = tuple(sorted(manifest.channels, key=lambda channel: channel.camera_slug))

    return {
        "dataset_slug": manifest.dataset_slug,
        "manifest_path": str(manifest.manifest_path),
        "channel_count": len(channels),
        "channels_by_camera_slug": {
            channel.camera_slug: _build_channel_health(channel)
            for channel in channels
        },
    }


__all__ = ["build_demo_dataset_health", "probe_replay_video"]
