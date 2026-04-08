from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from apps.api.results.package import (
    ReplayDatasetManifest,
    load_replay_dataset_manifest,
    load_replay_manifest_document,
)
from scripts.demo.validate_replay_dataset import TARGET_FPS, TARGET_HEIGHT, TARGET_WIDTH


def normalize_video(
    input_path: Path,
    output_path: Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-i",
            str(input_path),
            "-vf",
            (
                f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=decrease,"
                f"pad={TARGET_WIDTH}:{TARGET_HEIGHT}:(ow-iw)/2:(oh-ih)/2"
            ),
            "-r",
            f"{TARGET_FPS:g}",
            "-pix_fmt",
            "yuv420p",
            "-an",
            "-c:v",
            "libx264",
            str(output_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip() or "ffmpeg normalization failed"
        raise RuntimeError(message)


def write_normalized_manifest(
    source_manifest: ReplayDatasetManifest,
    *,
    source_manifest_document: dict[str, object],
    output_root: Path,
    normalized_channels: list[dict[str, object]],
) -> Path:
    preserved_fields = {
        key: value
        for key, value in source_manifest_document.items()
        if key not in {"dataset_slug", "dataset_start_at", "channels"}
    }
    manifest_payload = {
        "dataset_slug": f"{source_manifest.dataset_slug}-normalized-h264-720p25",
        "dataset_start_at": source_manifest.dataset_start_at.isoformat().replace("+00:00", "Z"),
        **preserved_fields,
        "channels": normalized_channels,
    }
    manifest_path = output_root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")
    return manifest_path


def normalize_replay_dataset(
    *,
    manifest_path: Path,
    output_root: Path,
    ffmpeg_bin: str = "ffmpeg",
) -> Path:
    source_manifest = load_replay_dataset_manifest(manifest_path)
    source_manifest_document = load_replay_manifest_document(manifest_path)
    videos_root = output_root / "videos"
    results_root = output_root / "results"
    videos_root.mkdir(parents=True, exist_ok=True)
    results_root.mkdir(parents=True, exist_ok=True)

    normalized_channels: list[dict[str, object]] = []
    for channel in source_manifest.channels:
        normalized_video_path = videos_root / channel.video_path.name
        normalize_video(channel.video_path, normalized_video_path, ffmpeg_bin=ffmpeg_bin)

        normalized_result_path = results_root / channel.result_path.name
        shutil.copy2(channel.result_path, normalized_result_path)

        normalized_channels.append(
            {
                "camera_slug": channel.camera_slug,
                "video_relpath": normalized_video_path.relative_to(output_root).as_posix(),
                "result_relpath": normalized_result_path.relative_to(output_root).as_posix(),
                "offset_ms": channel.offset_ms,
                "fps": TARGET_FPS,
            }
        )

    return write_normalized_manifest(
        source_manifest,
        source_manifest_document=source_manifest_document,
        output_root=output_root,
        normalized_channels=normalized_channels,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Normalize a replay dataset to deterministic H.264 720p25 assets.")
    parser.add_argument(
        "--manifest",
        type=Path,
        required=True,
        help="Path to the source replay dataset manifest.json file.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        required=True,
        help="Destination directory for the normalized manifest, videos, and result JSONLs.",
    )
    parser.add_argument(
        "--ffmpeg-bin",
        default="ffmpeg",
        help="ffmpeg executable used to normalize replay videos.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    manifest_path = normalize_replay_dataset(
        manifest_path=args.manifest,
        output_root=args.output_root,
        ffmpeg_bin=args.ffmpeg_bin,
    )
    print(f"Normalized replay dataset written to {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
