"""Register demo MP4 files as recording segments for history playback.

The realtime demo uses the MP4 files in ``runtime/demo/results/videos`` directly,
while the history page intentionally reads from ``recording_segments`` and HLS.
This script bridges those two worlds for local graduation demos by extracting
JPEG frames for selected demo cameras and inserting finalized recording segment
rows that point at the generated frame directories.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path

from sqlalchemy import create_engine, text

from apps.api.settings import get_settings

DEFAULT_CAMERA_SLUGS = ("demo-01", "demo-02", "demo-03")


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _load_manifest(manifest_path: Path) -> dict[str, object]:
    if not manifest_path.exists():
        raise FileNotFoundError(f"Demo manifest does not exist: {manifest_path}")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _manifest_channels(manifest: dict[str, object]) -> dict[str, dict[str, object]]:
    raw_channels = manifest.get("channels")
    if not isinstance(raw_channels, list):
        raise ValueError("Demo manifest must contain a channels list")
    channels: dict[str, dict[str, object]] = {}
    for raw_channel in raw_channels:
        if not isinstance(raw_channel, dict):
            continue
        slug = raw_channel.get("camera_slug")
        if isinstance(slug, str):
            channels[slug] = raw_channel
    return channels


def _probe_video(video_path: Path) -> tuple[float, int, float]:
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=avg_frame_rate,duration,nb_frames",
            "-of",
            "json",
            str(video_path),
        ],
        text=True,
    )
    stream = json.loads(raw)["streams"][0]
    fps = float(Fraction(stream["avg_frame_rate"]))
    duration = float(stream["duration"])
    frame_count = int(stream.get("nb_frames") or round(duration * fps))
    return fps, frame_count, duration


def _ensure_frames(video_path: Path, segment_dir: Path) -> int:
    segment_dir.mkdir(parents=True, exist_ok=True)
    existing_frames = list(segment_dir.glob("frame-*.jpg"))
    if existing_frames:
        return len(existing_frames)

    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video_path),
            "-q:v",
            "3",
            str(segment_dir / "frame-%06d.jpg"),
        ],
        check=True,
    )
    frame_count = len(list(segment_dir.glob("frame-*.jpg")))
    if frame_count <= 0:
        raise RuntimeError(f"No frames generated for {video_path}")
    return frame_count


def _resolve_camera_id(conn, camera_slug: str) -> int:
    camera_id = conn.execute(
        text("select id from cameras where slug = :camera_slug"),
        {"camera_slug": camera_slug},
    ).scalar_one_or_none()
    if camera_id is None:
        raise RuntimeError(f"Camera {camera_slug!r} does not exist. Run scripts.demo.seed_demo first.")
    return int(camera_id)


def _resolve_stream_session_id(
    conn,
    *,
    camera_id: int,
    camera_slug: str,
    wait_seconds: float,
    wait_interval: float,
) -> int:
    deadline = time.monotonic() + wait_seconds
    while True:
        stream_session_id = conn.execute(
            text(
                """
                select stream_session_id
                from frame_results
                where camera_id = :camera_id
                group by stream_session_id
                order by count(*) desc, stream_session_id desc
                limit 1
                """
            ),
            {"camera_id": camera_id},
        ).scalar_one_or_none()
        if stream_session_id is not None:
            return int(stream_session_id)
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"No frame_results found for {camera_slug}. "
                "Wait for replay ingest or rerun scripts.demo.seed_demo."
            )
        time.sleep(wait_interval)


def register_recordings(
    *,
    camera_slugs: tuple[str, ...],
    wait_seconds: float,
    wait_interval: float,
) -> None:
    settings = get_settings()
    manifest_path = settings.result_manifest_path
    manifest = _load_manifest(manifest_path)
    channels = _manifest_channels(manifest)
    dataset_start = _parse_datetime(str(manifest["dataset_start_at"]))
    engine = create_engine(settings.database_url, future=True)

    with engine.begin() as conn:
        for camera_slug in camera_slugs:
            channel = channels.get(camera_slug)
            if channel is None:
                raise RuntimeError(f"Camera slug {camera_slug!r} is missing from {manifest_path}")
            video_relpath = channel.get("video_relpath")
            if not isinstance(video_relpath, str):
                raise RuntimeError(f"Camera {camera_slug!r} has no video_relpath in {manifest_path}")

            video_path = settings.results_root / video_relpath
            if not video_path.exists():
                raise FileNotFoundError(f"Demo video does not exist: {video_path}")

            camera_id = _resolve_camera_id(conn, camera_slug)
            stream_session_id = _resolve_stream_session_id(
                conn,
                camera_id=camera_id,
                camera_slug=camera_slug,
                wait_seconds=wait_seconds,
                wait_interval=wait_interval,
            )
            fps, _video_frame_count, duration = _probe_video(video_path)
            start_at = dataset_start
            end_at = start_at + timedelta(seconds=duration)
            segment_dir = (
                settings.recordings_root
                / camera_slug
                / start_at.strftime("%Y/%m/%d/%H")
                / str(stream_session_id)
                / "segment-000000"
            )
            frame_count = _ensure_frames(video_path, segment_dir)
            metadata = {
                "camera_id": camera_id,
                "camera_slug": camera_slug,
                "stream_session_id": stream_session_id,
                "segment_index": 0,
                "start_timestamp": start_at.isoformat(),
                "end_timestamp": end_at.isoformat(),
                "frame_count": frame_count,
                "fps": fps,
                "status": "finalized",
                "integrity_flag": "ok",
                "source_video": str(video_path),
                "registered_from_demo_mp4": True,
            }
            (segment_dir / "metadata.json").write_text(
                json.dumps(metadata, indent=2),
                encoding="utf-8",
            )
            conn.execute(
                text(
                    """
                    delete from recording_segments
                    where camera_id = :camera_id
                      and local_path like :demo_recording_path_prefix
                    """
                ),
                {
                    "camera_id": camera_id,
                    "demo_recording_path_prefix": f"%/{camera_slug}/%",
                },
            )
            conn.execute(
                text(
                    """
                    insert into recording_segments (
                        camera_id, stream_session_id, segment_index,
                        start_timestamp, end_timestamp, local_path,
                        container, codec, fps, frame_count, duration_seconds,
                        status, integrity_flag, last_error, retention_expires_at
                    ) values (
                        :camera_id, :stream_session_id, 0,
                        :start_timestamp, :end_timestamp, :local_path,
                        'jpeg_sequence', 'mjpeg', :fps, :frame_count, :duration_seconds,
                        'finalized', 'ok', null, null
                    )
                    """
                ),
                {
                    "camera_id": camera_id,
                    "stream_session_id": stream_session_id,
                    "start_timestamp": start_at,
                    "end_timestamp": end_at,
                    "local_path": str(segment_dir),
                    "fps": fps,
                    "frame_count": frame_count,
                    "duration_seconds": duration,
                },
            )
            conn.execute(
                text(
                    """
                    update frame_results
                    set alignment_status = 'aligned'
                    where camera_id = :camera_id
                      and stream_session_id = :stream_session_id
                      and absolute_timestamp >= :start_timestamp
                      and absolute_timestamp < :end_timestamp
                    """
                ),
                {
                    "camera_id": camera_id,
                    "stream_session_id": stream_session_id,
                    "start_timestamp": start_at,
                    "end_timestamp": end_at,
                },
            )
            print(
                f"registered {camera_slug}: camera={camera_id}, session={stream_session_id}, "
                f"frames={frame_count}, fps={fps:g}, duration={duration:.3f}s"
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--camera-slugs",
        default=",".join(DEFAULT_CAMERA_SLUGS),
        help="Comma-separated demo camera slugs to register for history playback.",
    )
    parser.add_argument(
        "--wait-seconds",
        type=float,
        default=60.0,
        help="How long to wait for replay frame_results after starting demo sessions.",
    )
    parser.add_argument(
        "--wait-interval",
        type=float,
        default=2.0,
        help="Polling interval while waiting for replay frame_results.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    camera_slugs = tuple(slug.strip() for slug in args.camera_slugs.split(",") if slug.strip())
    if not camera_slugs:
        raise SystemExit("--camera-slugs must include at least one camera slug")
    register_recordings(
        camera_slugs=camera_slugs,
        wait_seconds=args.wait_seconds,
        wait_interval=args.wait_interval,
    )


if __name__ == "__main__":
    main()
