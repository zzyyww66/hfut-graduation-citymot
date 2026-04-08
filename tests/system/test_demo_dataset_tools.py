from __future__ import annotations

import json
from pathlib import Path

import pytest


def _write_replay_manifest(dataset_root: Path, *, channel_count: int) -> Path:
    channels: list[dict[str, object]] = []
    videos_root = dataset_root / "videos"
    results_root = dataset_root / "results"
    videos_root.mkdir(parents=True, exist_ok=True)
    results_root.mkdir(parents=True, exist_ok=True)

    for index in range(1, channel_count + 1):
        camera_slug = f"demo-{index:02d}"
        video_path = videos_root / f"{camera_slug}.mp4"
        result_path = results_root / f"{camera_slug}.jsonl"
        video_path.write_bytes(b"video")
        result_path.write_text('{"frame_index": 0}\n', encoding="utf-8")
        channels.append(
            {
                "camera_slug": camera_slug,
                "video_relpath": f"videos/{camera_slug}.mp4",
                "result_relpath": f"results/{camera_slug}.jsonl",
                "offset_ms": (index - 1) * 100,
                "fps": 12.0,
            }
        )

    manifest_path = dataset_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "dataset_slug": "phase8-demo14-boxmot-baseline",
                "dataset_start_at": "2026-03-31T02:00:00Z",
                "source_metadata": {
                    "tracking_baseline": {
                        "detector": "yolov8m_pretrain_crowdhuman.pt",
                        "tracker": "bytetrack",
                    }
                },
                "channels": channels,
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


def test_validate_replay_dataset_reports_mixed_codecs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts.demo import validate_replay_dataset as tool

    manifest_path = _write_replay_manifest(tmp_path / "dataset", channel_count=2)

    def fake_probe(video_path: Path, *, ffprobe_bin: str = "ffprobe") -> dict[str, object]:
        del ffprobe_bin
        codec_name = "mpeg4" if video_path.name == "demo-01.mp4" else "h264"
        return {
            "codec_name": codec_name,
            "profile": "Simple" if codec_name == "mpeg4" else "High",
            "width": 1280,
            "height": 720,
            "fps": 25.0,
            "duration_seconds": 2.0,
        }

    monkeypatch.setattr(tool, "probe_video_stream", fake_probe)

    exit_code = tool.main(
        [
            "--manifest",
            str(manifest_path),
            "--expected-channel-count",
            "2",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "mixed video codecs" in captured.out.lower()


def test_validate_replay_dataset_reports_legacy_16_channel_contract_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts.demo import validate_replay_dataset as tool

    manifest_path = _write_replay_manifest(tmp_path / "dataset", channel_count=14)

    monkeypatch.setattr(
        tool,
        "probe_video_stream",
        lambda _video_path, *, ffprobe_bin="ffprobe": {
            "codec_name": "h264",
            "profile": "High",
            "width": 1280,
            "height": 720,
            "fps": 25.0,
            "duration_seconds": 2.0,
        },
    )

    exit_code = tool.main(
        [
            "--manifest",
            str(manifest_path),
            "--expected-channel-count",
            "16",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "expected channel contract" in captured.out.lower()
    assert "16" in captured.out
    assert "14" in captured.out


def test_validate_replay_dataset_reports_malformed_jsonl_as_validation_issue(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.demo import validate_replay_dataset as tool

    manifest_path = _write_replay_manifest(tmp_path / "dataset", channel_count=1)
    result_path = manifest_path.parent / "results" / "demo-01.jsonl"
    result_path.write_text('{"frame_index": 0}\n{"frame_index": \n', encoding="utf-8")

    monkeypatch.setattr(
        tool,
        "probe_video_stream",
        lambda _video_path, *, ffprobe_bin="ffprobe": {
            "codec_name": "h264",
            "profile": "High",
            "width": 1280,
            "height": 720,
            "fps": 25.0,
            "duration_seconds": 2.0,
        },
    )

    report = tool.validate_replay_dataset(
        manifest_path,
        expected_channel_count=1,
    )

    assert report.is_valid is False
    assert any("malformed jsonl" in issue.lower() for issue in report.issues)


@pytest.mark.parametrize(
    ("jsonl_body", "expected_issue_fragment"),
    [
        ("", "empty result jsonl"),
        ('["not-an-object"]\n', "must be an object"),
    ],
)
def test_validate_replay_dataset_reports_empty_or_invalid_jsonl_content(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    jsonl_body: str,
    expected_issue_fragment: str,
) -> None:
    from scripts.demo import validate_replay_dataset as tool

    manifest_path = _write_replay_manifest(tmp_path / "dataset", channel_count=1)
    result_path = manifest_path.parent / "results" / "demo-01.jsonl"
    result_path.write_text(jsonl_body, encoding="utf-8")

    monkeypatch.setattr(
        tool,
        "probe_video_stream",
        lambda _video_path, *, ffprobe_bin="ffprobe": {
            "codec_name": "h264",
            "profile": "High",
            "width": 1280,
            "height": 720,
            "fps": 25.0,
            "duration_seconds": 2.0,
        },
    )

    report = tool.validate_replay_dataset(
        manifest_path,
        expected_channel_count=1,
    )

    assert report.is_valid is False
    assert any(expected_issue_fragment in issue.lower() for issue in report.issues)


def test_validate_replay_dataset_reports_result_duration_exceeding_video_duration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.demo import validate_replay_dataset as tool

    manifest_path = _write_replay_manifest(tmp_path / "dataset", channel_count=1)
    result_path = manifest_path.parent / "results" / "demo-01.jsonl"
    result_path.write_text(
        "\n".join(
            [
                '{"frame_index": 0, "frame_timestamp_ms": 0}',
                '{"frame_index": 1, "frame_timestamp_ms": 500}',
                '{"frame_index": 2, "frame_timestamp_ms": 1000}',
                '{"frame_index": 3, "frame_timestamp_ms": 1500}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        tool,
        "probe_video_stream",
        lambda _video_path, *, ffprobe_bin="ffprobe": {
            "codec_name": "h264",
            "profile": "High",
            "width": 1280,
            "height": 720,
            "fps": 25.0,
            "duration_seconds": 1.0,
        },
    )

    report = tool.validate_replay_dataset(
        manifest_path,
        expected_channel_count=1,
    )

    assert report.is_valid is False
    assert any("video duration" in issue.lower() for issue in report.issues)


def test_normalize_replay_dataset_writes_new_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.demo import normalize_replay_dataset as tool

    source_root = tmp_path / "dataset"
    normalized_root = tmp_path / "normalized"
    manifest_path = _write_replay_manifest(source_root, channel_count=2)
    calls: list[tuple[Path, Path]] = []

    def fake_normalize_video(
        input_path: Path,
        output_path: Path,
        *,
        ffmpeg_bin: str = "ffmpeg",
    ) -> None:
        del ffmpeg_bin
        calls.append((input_path, output_path))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"normalized-video")

    monkeypatch.setattr(tool, "normalize_video", fake_normalize_video)

    output_manifest_path = tool.normalize_replay_dataset(
        manifest_path=manifest_path,
        output_root=normalized_root,
    )

    assert output_manifest_path == normalized_root / "manifest.json"
    assert output_manifest_path.exists()
    assert len(calls) == 2
    assert (normalized_root / "results" / "demo-01.jsonl").exists()
    assert (normalized_root / "videos" / "demo-01.mp4").exists()

    manifest_payload = json.loads(output_manifest_path.read_text(encoding="utf-8"))
    assert manifest_payload["dataset_slug"] == "phase8-demo14-boxmot-baseline-normalized-h264-720p25"
    assert manifest_payload["source_metadata"] == {
        "tracking_baseline": {
            "detector": "yolov8m_pretrain_crowdhuman.pt",
            "tracker": "bytetrack",
        }
    }
    assert manifest_payload["channels"][0]["video_relpath"] == "videos/demo-01.mp4"
    assert manifest_payload["channels"][0]["result_relpath"] == "results/demo-01.jsonl"
    assert manifest_payload["channels"][0]["fps"] == 25.0
