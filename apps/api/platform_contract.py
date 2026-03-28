from collections.abc import Sequence
from typing import Final


PHASE_ONE_TRACKING_BASELINE: Final[dict[str, str]] = {
    "detector": "yolov8m_pretrain_crowdhuman",
    "reid": "osnet_x0_25_msmt17",
    "tracker": "bytetrack",
    "tracker_config": "boxmot/configs/trackers/bytetrack_dual_tuned.yaml",
}

DUKE_DEMO_CAMERA_IDS: Final[tuple[str, ...]] = tuple(
    f"duke-{camera_index:02d}" for camera_index in range(1, 9)
)


def build_phase_one_contract() -> dict[str, dict[str, str | int | list[str]]]:
    """Return the Phase 1 frozen tracking and demo conventions.

    The values here intentionally avoid hard-coded local dataset paths so later
    phases can keep demo roots runtime-configured while still sharing one
    canonical detector/ReID/tracker contract.
    """

    return {
        "tracking_baseline": dict(PHASE_ONE_TRACKING_BASELINE),
        "demo_dataset": {
            "dataset": "DukeMTMC",
            "mode": "simulated_edge",
            "channel_count": len(DUKE_DEMO_CAMERA_IDS),
            "camera_ids": list(DUKE_DEMO_CAMERA_IDS),
            "video_root_policy": "runtime-configured",
        },
    }


__all__: Sequence[str] = [
    "DUKE_DEMO_CAMERA_IDS",
    "PHASE_ONE_TRACKING_BASELINE",
    "build_phase_one_contract",
]
