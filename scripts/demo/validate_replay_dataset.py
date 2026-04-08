from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from apps.api.results.package import (
    ReplayChannelManifest,
    ReplayDatasetManifest,
    ReplayDatasetManifestError,
    load_replay_dataset_manifest,
    resolve_result_frame_timestamp_ms,
)

TARGET_CODEC = "h264"
TARGET_WIDTH = 1280
TARGET_HEIGHT = 720
TARGET_FPS = 25.0


@dataclass(frozen=True)
class ReplayDatasetValidationReport:
    manifest: ReplayDatasetManifest
    issues: tuple[str, ...]
    video_metadata_by_camera_slug: dict[str, dict[str, Any]]

    @property
    def is_valid(self) -> bool:
        return not self.issues


@dataclass(frozen=True)
class ResultJsonlSummary:
    record_count: int
    last_timestamp_ms: int
    frame_interval_ms: int

    @property
    def minimum_duration_ms(self) -> int:
        return max(self.last_timestamp_ms + self.frame_interval_ms, self.frame_interval_ms, 1)


def _parse_frame_rate(raw_value: str | None) -> float | None:
    if raw_value is None:
        return None
    numerator, separator, denominator = raw_value.partition("/")
    try:
        if separator:
            denominator_value = float(denominator)
            if denominator_value == 0:
                return None
            return round(float(numerator) / denominator_value, 6)
        return round(float(raw_value), 6)
    except (TypeError, ValueError):
        return None


def _parse_float(raw_value: object) -> float | None:
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None
    return round(value, 6)


def _resolve_frame_interval_ms(
    channel: ReplayChannelManifest,
    frame_timestamps_ms: list[int],
) -> int:
    positive_deltas = [
        frame_timestamps_ms[index] - frame_timestamps_ms[index - 1]
        for index in range(1, len(frame_timestamps_ms))
        if frame_timestamps_ms[index] > frame_timestamps_ms[index - 1]
    ]
    if positive_deltas:
        return max(min(positive_deltas), 1)
    if channel.fps is not None and channel.fps > 0:
        return max(int(round(1000.0 / channel.fps)), 1)
    return 1


def summarize_result_jsonl(channel: ReplayChannelManifest) -> tuple[ResultJsonlSummary | None, tuple[str, ...]]:
    try:
        raw_lines = channel.result_path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None, (f"Missing result JSONL for {channel.camera_slug}: {channel.result_path}",)

    frame_timestamps_ms: list[int] = []
    previous_timestamp_ms: int | None = None
    record_count = 0

    for line_number, line in enumerate(raw_lines, start=1):
        if not line.strip():
            continue

        record_count += 1

        try:
            raw_record = json.loads(line)
        except json.JSONDecodeError as error:
            return None, (
                f"Malformed JSONL for {channel.camera_slug} line {line_number}: {error.msg}.",
            )
        if not isinstance(raw_record, dict):
            return None, (
                "Invalid result JSONL content for "
                f"{channel.camera_slug} line {line_number}: record must be an object.",
            )

        frame_index = raw_record.get("frame_index")
        if isinstance(frame_index, bool) or not isinstance(frame_index, int):
            return None, (
                "Invalid result JSONL content for "
                f"{channel.camera_slug} line {line_number}: integer frame_index is required.",
            )

        try:
            frame_timestamp_ms = resolve_result_frame_timestamp_ms(raw_record, channel)
        except ReplayDatasetManifestError as error:
            return None, (
                "Invalid result JSONL content for "
                f"{channel.camera_slug} line {line_number}: {error}",
            )

        if previous_timestamp_ms is not None and frame_timestamp_ms < previous_timestamp_ms:
            return None, (
                "Invalid result JSONL content for "
                f"{channel.camera_slug} line {line_number}: "
                f"frame_timestamp_ms {frame_timestamp_ms} is earlier than {previous_timestamp_ms}.",
            )

        frame_timestamps_ms.append(frame_timestamp_ms)
        previous_timestamp_ms = frame_timestamp_ms

    if record_count == 0:
        return None, (f"Empty result JSONL for {channel.camera_slug}: {channel.result_path}",)

    return (
        ResultJsonlSummary(
            record_count=record_count,
            last_timestamp_ms=frame_timestamps_ms[-1],
            frame_interval_ms=_resolve_frame_interval_ms(channel, frame_timestamps_ms),
        ),
        (),
    )


def probe_video_stream(video_path: Path, *, ffprobe_bin: str = "ffprobe") -> dict[str, Any] | None:
    try:
        completed = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name,profile,width,height,avg_frame_rate,r_frame_rate",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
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

    raw_format = payload.get("format", {})
    if not isinstance(raw_format, dict):
        raw_format = {}

    fps = _parse_frame_rate(
        stream.get("avg_frame_rate") if stream.get("avg_frame_rate") else stream.get("r_frame_rate")
    )
    width = stream.get("width")
    height = stream.get("height")
    duration_seconds = _parse_float(raw_format.get("duration"))

    return {
        "codec_name": stream.get("codec_name"),
        "profile": stream.get("profile"),
        "width": int(width) if isinstance(width, int) else None,
        "height": int(height) if isinstance(height, int) else None,
        "fps": fps,
        "duration_seconds": duration_seconds,
    }


def validate_replay_dataset(
    manifest_path: Path,
    *,
    expected_channel_count: int = 14,
    ffprobe_bin: str = "ffprobe",
) -> ReplayDatasetValidationReport:
    manifest = load_replay_dataset_manifest(manifest_path)
    issues: list[str] = []
    video_metadata_by_camera_slug: dict[str, dict[str, Any]] = {}

    if len(manifest.channels) != expected_channel_count:
        issues.append(
            "Expected channel contract "
            f"{expected_channel_count} cameras but manifest contains {len(manifest.channels)}."
        )

    codec_names: set[str] = set()
    resolutions: set[tuple[int, int]] = set()
    fps_values: set[float] = set()

    for channel in manifest.channels:
        result_summary: ResultJsonlSummary | None = None
        if not channel.result_path.is_file():
            issues.append(f"Missing result JSONL for {channel.camera_slug}: {channel.result_path}")
        else:
            result_summary, result_issues = summarize_result_jsonl(channel)
            issues.extend(result_issues)

        if not channel.video_path.is_file():
            issues.append(
                f"Missing video file for {channel.camera_slug}: {channel.video_path}"
            )
            continue

        metadata = probe_video_stream(channel.video_path, ffprobe_bin=ffprobe_bin)
        if metadata is None:
            issues.append(
                f"Unable to probe video metadata for {channel.camera_slug}: {channel.video_path}"
            )
            continue

        video_metadata_by_camera_slug[channel.camera_slug] = metadata

        codec_name = metadata.get("codec_name")
        width = metadata.get("width")
        height = metadata.get("height")
        fps = metadata.get("fps")
        duration_seconds = metadata.get("duration_seconds")

        if isinstance(codec_name, str) and codec_name:
            codec_names.add(codec_name)
        if isinstance(width, int) and isinstance(height, int):
            resolutions.add((width, height))
        if isinstance(fps, float) and fps > 0:
            fps_values.add(fps)
        if result_summary is not None and isinstance(duration_seconds, float) and duration_seconds > 0:
            video_duration_ms = max(int(round(duration_seconds * 1000.0)), 1)
            tolerance_ms = max(result_summary.frame_interval_ms, 100)
            if result_summary.minimum_duration_ms > video_duration_ms + tolerance_ms:
                issues.append(
                    "Result JSONL for "
                    f"{channel.camera_slug} exceeds probed video duration: results require at least "
                    f"{result_summary.minimum_duration_ms / 1000.0:.3f}s but video is {duration_seconds:.3f}s."
                )

    if len(codec_names) > 1:
        issues.append(f"Mixed video codecs detected: {', '.join(sorted(codec_names))}.")
    if len(resolutions) > 1:
        rendered = ", ".join(f"{width}x{height}" for width, height in sorted(resolutions))
        issues.append(f"Mixed video resolutions detected: {rendered}.")
    if len(fps_values) > 1:
        issues.append(
            "Mixed video frame rates detected: "
            f"{', '.join(str(value) for value in sorted(fps_values))}."
        )

    if codec_names and codec_names != {TARGET_CODEC}:
        issues.append(
            f"Dataset is not normalized to target codec {TARGET_CODEC}: {', '.join(sorted(codec_names))}."
        )
    if resolutions and resolutions != {(TARGET_WIDTH, TARGET_HEIGHT)}:
        rendered = ", ".join(f"{width}x{height}" for width, height in sorted(resolutions))
        issues.append(
            "Dataset is not normalized to target resolution "
            f"{TARGET_WIDTH}x{TARGET_HEIGHT}: {rendered}."
        )
    if fps_values and fps_values != {TARGET_FPS}:
        issues.append(
            f"Dataset is not normalized to target fps {TARGET_FPS:g}: "
            f"{', '.join(str(value) for value in sorted(fps_values))}."
        )

    return ReplayDatasetValidationReport(
        manifest=manifest,
        issues=tuple(issues),
        video_metadata_by_camera_slug=video_metadata_by_camera_slug,
    )


def render_validation_report(report: ReplayDatasetValidationReport) -> str:
    manifest = report.manifest
    lines = [
        "Replay dataset validation report",
        f"Manifest: {manifest.manifest_path}",
        f"Dataset slug: {manifest.dataset_slug}",
        f"Channel count: {len(manifest.channels)}",
    ]
    if report.video_metadata_by_camera_slug:
        codec_names = sorted(
            {
                str(metadata["codec_name"])
                for metadata in report.video_metadata_by_camera_slug.values()
                if metadata.get("codec_name")
            }
        )
        if codec_names:
            lines.append(f"Detected codecs: {', '.join(codec_names)}")
    if report.issues:
        lines.append("Validation issues:")
        lines.extend(f"- {issue}" for issue in report.issues)
    else:
        lines.append(
            "Validation passed: manifest integrity is sound and videos are normalized to "
            f"{TARGET_CODEC} {TARGET_WIDTH}x{TARGET_HEIGHT} {TARGET_FPS:g}fps."
        )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate the Phase 8 replay dataset package.")
    parser.add_argument(
        "--manifest",
        type=Path,
        required=True,
        help="Path to the replay dataset manifest.json file.",
    )
    parser.add_argument(
        "--expected-channel-count",
        type=int,
        default=14,
        help="Expected number of replay channels for the current dataset contract.",
    )
    parser.add_argument(
        "--ffprobe-bin",
        default="ffprobe",
        help="ffprobe executable used to inspect video metadata.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    report = validate_replay_dataset(
        args.manifest,
        expected_channel_count=args.expected_channel_count,
        ffprobe_bin=args.ffprobe_bin,
    )
    print(render_validation_report(report))
    return 0 if report.is_valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
