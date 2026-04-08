from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


class ReplayDatasetManifestError(ValueError):
    """Raised when the active replay manifest is missing or malformed."""


@dataclass(frozen=True)
class ReplayChannelManifest:
    camera_slug: str
    video_path: Path
    result_path: Path
    offset_ms: int
    fps: float | None = None


@dataclass(frozen=True)
class ReplayDatasetManifest:
    dataset_slug: str
    dataset_start_at: datetime
    manifest_path: Path
    channels: tuple[ReplayChannelManifest, ...]

    @property
    def channels_by_camera_slug(self) -> dict[str, ReplayChannelManifest]:
        return {channel.camera_slug: channel for channel in self.channels}


def _required_mapping(value: Any, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReplayDatasetManifestError(f"Manifest field '{field_name}' must be an object")
    return value


def _required_string(payload: dict[str, Any], field_name: str) -> str:
    value = payload.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise ReplayDatasetManifestError(f"Manifest field '{field_name}' is required")
    return value


def _required_int(payload: dict[str, Any], field_name: str) -> int:
    value = payload.get(field_name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReplayDatasetManifestError(f"Manifest field '{field_name}' must be an integer")
    return value


def _optional_positive_float(payload: dict[str, Any], field_name: str) -> float | None:
    if field_name not in payload:
        return None
    value = payload[field_name]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or float(value) <= 0:
        raise ReplayDatasetManifestError(f"Manifest field '{field_name}' must be a positive number")
    return float(value)


def _parse_datetime(value: str, field_name: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReplayDatasetManifestError(f"Manifest field '{field_name}' must be an ISO-8601 datetime") from exc


def _resolve_contained_path(base_dir: Path, relpath: str, field_name: str) -> Path:
    candidate = (base_dir / relpath).resolve(strict=False)
    dataset_root = base_dir.resolve(strict=False)
    if not candidate.is_relative_to(dataset_root):
        raise ReplayDatasetManifestError(f"Manifest field '{field_name}' must stay within the dataset root")
    return candidate


def load_replay_manifest_document(manifest_path: Path) -> dict[str, Any]:
    try:
        raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ReplayDatasetManifestError(f"Replay manifest not found: {manifest_path}") from exc
    except json.JSONDecodeError as exc:
        raise ReplayDatasetManifestError(f"Replay manifest is not valid JSON: {manifest_path}") from exc

    return _required_mapping(raw_manifest, "manifest")


def load_replay_dataset_manifest(manifest_path: Path) -> ReplayDatasetManifest:
    manifest = load_replay_manifest_document(manifest_path)
    dataset_slug = _required_string(manifest, "dataset_slug")
    dataset_start_at = _parse_datetime(_required_string(manifest, "dataset_start_at"), "dataset_start_at")

    raw_channels = manifest.get("channels")
    if not isinstance(raw_channels, list) or not raw_channels:
        raise ReplayDatasetManifestError("Manifest field 'channels' must be a non-empty list")

    base_dir = manifest_path.parent
    channels: list[ReplayChannelManifest] = []
    seen_camera_slugs: set[str] = set()
    for index, raw_channel in enumerate(raw_channels):
        channel = _required_mapping(raw_channel, f"channels[{index}]")
        camera_slug = _required_string(channel, "camera_slug")
        if camera_slug in seen_camera_slugs:
            raise ReplayDatasetManifestError(f"Duplicate camera_slug '{camera_slug}' in replay manifest")
        seen_camera_slugs.add(camera_slug)

        channels.append(
            ReplayChannelManifest(
                camera_slug=camera_slug,
                video_path=_resolve_contained_path(base_dir, _required_string(channel, "video_relpath"), "video_relpath"),
                result_path=_resolve_contained_path(
                    base_dir,
                    _required_string(channel, "result_relpath"),
                    "result_relpath",
                ),
                offset_ms=_required_int(channel, "offset_ms"),
                fps=_optional_positive_float(channel, "fps"),
            )
        )

    return ReplayDatasetManifest(
        dataset_slug=dataset_slug,
        dataset_start_at=dataset_start_at,
        manifest_path=manifest_path,
        channels=tuple(channels),
    )


def resolve_result_frame_timestamp_ms(raw_record: dict[str, object], channel: ReplayChannelManifest) -> int:
    explicit_timestamp = raw_record.get("frame_timestamp_ms")
    if isinstance(explicit_timestamp, (int, float)) and not isinstance(explicit_timestamp, bool):
        return int(explicit_timestamp)

    frame_index = raw_record.get("frame_index")
    if isinstance(frame_index, bool) or not isinstance(frame_index, int):
        raise ReplayDatasetManifestError(
            "Result record must include integer frame_index when frame_timestamp_ms is absent"
        )
    if channel.fps is None or channel.fps <= 0:
        raise ReplayDatasetManifestError(
            f"Channel '{channel.camera_slug}' requires fps when frame_timestamp_ms is absent"
        )

    return int(round((frame_index / channel.fps) * 1000))


__all__ = [
    "ReplayChannelManifest",
    "ReplayDatasetManifest",
    "ReplayDatasetManifestError",
    "load_replay_dataset_manifest",
    "load_replay_manifest_document",
    "resolve_result_frame_timestamp_ms",
]
