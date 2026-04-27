# **BoxMOT**: Pluggable SOTA multi-object tracking modules for segmentation, object detection and pose estimation models

<div align="center" markdown="1">

  <img width="640"
       src="https://github.com/mikel-brostrom/boxmot/releases/download/v12.0.0/output_640.gif"
       alt="BoxMot demo">
  <br> <!-- one blank line -->

  <a href="https://trendshift.io/repositories/13239" target="_blank"><img src="https://trendshift.io/api/badge/repositories/13239" alt="mikel-brostrom%2Fboxmot | Trendshift" style="width: 250px; height: 55px;" width="250" height="55"/></a>

  [![CI](https://github.com/mikel-brostrom/yolov8_tracking/actions/workflows/ci.yml/badge.svg)](https://github.com/mikel-brostrom/yolov8_tracking/actions/workflows/ci.yml)
  [![PyPI version](https://badge.fury.io/py/boxmot.svg)](https://badge.fury.io/py/boxmot)
  [![downloads](https://static.pepy.tech/badge/boxmot)](https://pepy.tech/project/boxmot)
  [![license](https://img.shields.io/badge/license-AGPL%203.0-blue)](https://github.com/mikel-brostrom/boxmot/blob/master/LICENSE)
  [![python-version](https://img.shields.io/pypi/pyversions/boxmot)](https://badge.fury.io/py/boxmot)
  [![colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/drive/18nIqkBr68TkK8dHdarxTco6svHUJGggY?usp=sharing)
  [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.8132989.svg)](https://doi.org/10.5281/zenodo.8132989)
  [![docker pulls](https://img.shields.io/docker/pulls/boxmot/boxmot?logo=docker)](https://hub.docker.com/r/boxmot/boxmot)
  [![discord](https://img.shields.io/discord/1377565354326495283?logo=discord&label=discord&labelColor=fff&color=5865f2)](https://discord.gg/tUmFEcYU4q)
  [![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/mikel-brostrom/boxmot)

</div>


## 🚀 Key Features

- **Pluggable Architecture**  
  Easily swap in/out SOTA multi-object trackers.

- **Universal Model Support**  
  Integrate with any segmentation, object-detection and pose-estimation models that outputs bounding boxes

- **Benchmark-Ready**  
  Local evaluation pipelines for MOT17, MOT20, and DanceTrack ablation datasets with "official" ablation detectors

- **Performance Modes**
  - **Motion-only**: for lightweight, CPU-efficient, high-FPS performance 
  - **Motion + Appearance**: Combines motion cues with appearance embeddings ([CLIPReID](https://arxiv.org/pdf/2211.13977.pdf), [LightMBN](https://arxiv.org/pdf/2101.10774.pdf), [OSNet](https://arxiv.org/pdf/1905.00953.pdf)) to maximize identity consistency and accuracy at a higher computational cost

- **Reusable Detections & Embeddings**  
  Save once, run evaluations with no redundant preprocessing lightning fast.


## 📊 Benchmark Results (MOT17 ablation split)

<div align="center" markdown="1">

<!-- START TRACKER TABLE -->
| Tracker | Status  | HOTA↑ | MOTA↑ | IDF1↑ | FPS |
| :-----: | :-----: | :---: | :---: | :---: | :---: |
| [botsort](https://arxiv.org/abs/2206.14651) | ✅ | 69.418 | 78.232 | 81.812 | 46 |
| [boosttrack](https://arxiv.org/abs/2408.13003) | ✅ | 69.254 | 75.921 | 83.205 | 25 |
| [strongsort](https://arxiv.org/abs/2202.13514) | ✅ | 68.05 | 76.185 | 80.763 | 17 |
| [deepocsort](https://arxiv.org/abs/2302.11813) | ✅ | 67.796 | 75.868 | 80.514 | 12 |
| [bytetrack](https://arxiv.org/abs/2110.06864) | ✅ | 67.68 | 78.039 | 79.157 | 1265 |
| [hybridsort](https://arxiv.org/abs/2308.00783) | ✅ | 67.39 | 74.127 | 79.105 | 25 |
| [ocsort](https://arxiv.org/abs/2203.14360) | ✅ | 66.441 | 74.548 | 77.899 | 1483 |

<!-- END TRACKER TABLE -->

<sub> NOTES: Evaluation was conducted on the second half of the MOT17 training set, as the validation set is not publicly available and the ablation detector was trained on the first half. We employed [pre-generated detections and embeddings](https://github.com/mikel-brostrom/boxmot/releases/download/v11.0.9/runs2.zip). Each tracker was configured using the default parameters from their official repositories. </sub>

</div>

</details>


## 🔧 Installation

Install the `boxmot` package, including all requirements, in a Python>=3.9 environment:

```bash
pip install boxmot
```

If you want to contribute to this package check how to contribute [here](https://github.com/mikel-brostrom/boxmot/blob/master/CONTRIBUTING.md)

## System Apps

Phase 1 adds a minimal center-platform shell beside the existing BoxMOT algorithm code.

```bash
cp .env.system.example .env
./scripts/dev/start_system.sh
uv sync --all-extras --all-groups
uv run alembic upgrade head
uv run python -m apps.api.bootstrap.seed_rbac
uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000
npm --prefix apps/web install
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

Backend health check:

```bash
curl http://localhost:8000/api/v1/healthz
```

## Phase 2 Authentication Bootstrap

After migrating the database, seed the canonical Phase 2 roles and the bootstrap admin user:

```bash
uv run python -m apps.api.bootstrap.seed_rbac
```

Change the placeholder auth secret and bootstrap admin password in `.env` before the first seed outside local demos.

Then sign in with the values from `.env`:

- email: `CITYMOT_BOOTSTRAP_ADMIN_EMAIL`
- password: `CITYMOT_BOOTSTRAP_ADMIN_PASSWORD`

## Phase 3 Device Workflow

Phase 3 activates `/devices` as the first operational workspace in the web shell.

1. Sign in as the seeded Phase 2 system admin.
2. Create an edge node and one or more cameras.
3. Configure camera sources as `file`, `simulated_edge`, or `rtsp`.
4. Start and stop unified ingestion sessions directly from the web UI.
5. Inspect live runtime source resolution, reconnect attempts, and heartbeat freshness for each camera session.

## Phase 4 Recording Workflow

Recording health and recent segments now surface inside `/devices`.
Use the inline time-range query to inspect indexed segments and explicit gaps.

1. Start a `file` or `simulated_edge` camera session from `/devices`.
2. Wait for recording health to become `recording` and inspect the latest finalized or partial segment.
3. Use the inline time-range query to inspect indexed segments and explicit gaps.
4. Treat `failed` or `partial` segments as degraded recording coverage rather than continuous history.
5. RTSP remains contract-only for persisted recording segments in Phase 4.

## Phase 5 Structured Result Replay Workflow

The active Phase 8 replay dataset contract is the 14-camera package rooted at `runtime/demo/results`:

- `manifest.json`
- `results/demo-01.jsonl` through `results/demo-14.jsonl`
- `videos/demo-01.mp4` through `videos/demo-14.mp4`

This replay package is operationally lighter than BoxMOT detector cache trees such as `dets/` and `embs/`, but it is still sizable on disk in the current worktree at about `546 MB`.

1. Put the active replay manifest and per-camera JSONL outputs under `runtime/demo/results`.
2. Keep the manifest camera slugs aligned with the platform cameras, for example `demo-01` through `demo-14`.
3. Set `CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json` in `.env`.
4. Keep `CITYMOT_EDGE_INGEST_API_BASE_URL=http://127.0.0.1:8000/api/v1` and `CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token` aligned between the API runtime and the simulated replay publisher.
5. Start the API and web shells, then start simulated-edge camera sessions from `/devices`.
6. Open `/realtime` to verify replay dataset status, last successful ingest time, duplicate deliveries, latest channel error, and recent overlay output.
7. Validate the current replay package before a demo:

```bash
uv run python -m scripts.demo.validate_replay_dataset --manifest runtime/demo/results/manifest.json
```

The validator reports manifest mismatches, missing JSONL/video artifacts, malformed or empty JSONL, result-duration mismatches, and mixed codec/fps/resolution distributions. It exits non-zero while the package remains heterogeneous or unnormalized.

8. If you need a deterministic demo package, generate a normalized H.264 720p25 copy instead of mutating the source package:

```bash
uv run python -m scripts.demo.normalize_replay_dataset \
  --manifest runtime/demo/results/manifest.json \
  --output-root runtime/demo/results-normalized
```

9. Query the protected result status API directly when needed:

```bash
curl -H "Authorization: Bearer <access-token>" "http://localhost:8000/api/v1/results/statuses?camera_ids=1"
```

## Phase 6 Realtime Dashboard Workflow

Phase 6 turns `/realtime` into the operator control-tower surface for live focus handoffs, incident review, and ticket-scoped HLS playback.
The API materializes ticket-scoped HLS playlists and transport stream assets under `runtime/hls`.

Keep the Phase 6 runtime defaults aligned in `.env`:

```bash
CITYMOT_REALTIME_HLS_ROOT=runtime/hls
CITYMOT_REALTIME_WS_TICKET_TTL_SECONDS=30
CITYMOT_REALTIME_MEDIA_TICKET_TTL_SECONDS=120
CITYMOT_REALTIME_EVENT_LIMIT=25
CITYMOT_REALTIME_HLS_SEGMENT_SECONDS=2
CITYMOT_REALTIME_HLS_PLAYLIST_LENGTH=6
CITYMOT_REALTIME_PUBLICATION_POLICY=full_grid
CITYMOT_REALTIME_HLS_TILE_WIDTH=480
CITYMOT_REALTIME_HLS_TILE_HEIGHT=270
CITYMOT_REALTIME_HLS_PRIMARY_WIDTH=1280
CITYMOT_REALTIME_HLS_PRIMARY_HEIGHT=720
```

For truthful 14-camera demo playback, keep `CITYMOT_REALTIME_PUBLICATION_POLICY=full_grid`. `bounded_grid` and `focus_only` are reduced-capacity operating modes and should not be presented as full live mosaic playback.

1. Run `./scripts/dev/start_system.sh` so the runtime roots for recordings, result replay, and HLS materialization exist before the API starts.
2. Start the API and web shells, then sign in as an operator with `realtime:view`.
3. Start one or more camera sessions from `/devices` so recording segments and replay updates are available to the control tower.
4. Open `/realtime` to monitor the control-tower rail, the primary focus stream, and the unified incident stack.
5. Use the focus controls to switch between auto-follow, manual lock, and return modes while incidents are active.
6. Treat the snapshot-hold banner as a degraded realtime transport signal: the dashboard is showing the last synchronized state while the websocket reconnects.

## Phase 8 Automatic Realtime Analysis Bootstrap

Starting a camera session from `/devices` automatically bootstraps analysis.

- The active Phase 8 demo path is replay-dataset reuse from `runtime/demo/results/manifest.json` plus per-camera JSONL and MP4 files.
- If a camera slug is present in that replay dataset and its JSONL validates, startup binds the session to replay reuse first and the UI reports `replay_dataset` as the active monitoring source.
- `runtime/demo/cache/<camera-slug>/` is optional fixed demo cache, not the default replay dataset path.
- Fixed demo-cache reuse is controlled by `CITYMOT_DEMO_CACHE_ENABLED` and `CITYMOT_DEMO_CACHE_CAMERA_IDS`, and only runs after replay-dataset reuse is unavailable.
- When enabled, fixed demo-cache reuse only succeeds when the canonical `<camera-slug>-demo-cache` result still has database frame coverage and the matching disk package validates successfully.
- If that disk package is missing or invalid, startup treats fixed demo cache as a miss and the UI does not claim fixed-cache readiness.
- If neither replay reuse nor fixed demo cache is available, the backend creates an automatic `auto_startup` live analysis job and the UI stays in an analyzing state until overlay coverage arrives.
- The first successful `auto_startup` run for an eligible demo camera can still materialize `runtime/demo/cache/<camera-slug>/` and canonically promote the result version to `<camera-slug>-demo-cache`.
- If an `auto_startup` job for the same camera and active session is already queued or processing, the platform reuses that job instead of creating a duplicate.
- If the bootstrap path itself fails, `/devices` and `/realtime` truthfully show degraded analysis state while the session remains available for video-only monitoring.
- `/history` remains version-aware, but history defaults to the active monitoring result version while preserving manual alternate selection.

## Phase 8 Verification

Verified on 2026-04-07 in the `phase-8-historical-reanalysis-versioning` worktree:

- Backend:

```bash
uv run pytest tests/system/test_results_dataset_health.py tests/system/test_demo_dataset_tools.py tests/system/test_analysis_binding.py tests/system/test_startup_orchestrator.py tests/system/test_history_api.py tests/system/test_results_service.py tests/system/test_result_replay_runtime.py tests/system/test_realtime_projection_revision.py tests/system/test_realtime_publication_policy.py tests/system/test_realtime_ws_api.py tests/system/test_result_models.py tests/system/test_results_api.py tests/system/test_realtime_api.py tests/system/test_stream_sessions.py tests/system/test_runtime_files.py -q
```

  Result: `256 passed`

- Frontend:

```bash
npm --prefix apps/web test -- --run
```

  Result: `143 passed`

- Runtime smoke:

```bash
uv run python -m apps.api.main
uv run python -m scripts.demo.validate_replay_dataset --manifest runtime/demo/results/manifest.json
```

  Results:
  `python -m apps.api.main` exited `0`.
  The dataset validator exited `1` and reported the current mixed codec, resolution, and fps distribution, which is expected until a normalized package is generated.

## Phase 1 Frozen Defaults

- Tracking baseline: `yolov8m_pretrain_crowdhuman` detector + `osnet_x0_25_msmt17` ReID + `bytetrack` with `boxmot/configs/trackers/bytetrack_dual_tuned.yaml`.
- Demo stream convention: 14 simulated-edge replay channels named `demo-01` through `demo-14`, mapped to user-provided video streams.
- Demo video roots stay runtime-configured; Phase 1 does not hard-code local video dataset paths into platform boot code.
- These defaults are also exposed through `GET /api/v1/meta` so later phases reuse one canonical platform contract.

## 💻 CLI

BoxMOT provides a unified CLI with a simple syntax:

```bash
boxmot MODE DETECTOR REID TRACKER ARGS

Where:
  MODE      (required) one of [track, eval, tune, generate, export]
  DETECTOR  (optional) YOLO model like yolov8n, yolov9c, yolo11m, yolox_x
  REID      (optional) ReID model like osnet_x0_25_msmt17, mobilenetv2_x1_4
  TRACKER   (optional) one of [deepocsort, botsort, bytetrack, strongsort, ocsort, hybridsort, boosttrack]
  ARGS      (optional) 'arg=value' pairs that override defaults
```

**Quick Examples:**
```bash
# Track with webcam, save results, show basic results
boxmot track rtdetr_v2_r101vd osnet_x0_25_msmt17 deepocsort --source 0 --show --save

# Track a video file, save results, show trajectories + lost tracks
boxmot track yolov8n osnet_x0_25_msmt17 botsort --source video.mp4 --save --show-trajectories --show-lost

# Evaluate on MOT dataset
boxmot eval yolox_x_MOT17_ablation lmbn_n_duke botsort --source MOT17-ablation

# Evaluate on MOT dataset + GBRC postprocessing
boxmot eval yolox_x_MOT17_ablation lmbn_n_duke botsort --source MOT17-ablation --postprocessing gbrc

# Tune ocsort's hyperparameters for visdrone
boxmot tune yolox_x_dancetrack_ablation lmbn_n_duke ocsort --source visdrone-ablation --n-trials 10

# Export ReID model with dynamic sized input
boxmot export --weights osnet_x0_25_msmt17.pt --include onnx --include engine dynamic
```

## 🐍 PYTHON

Seamlessly integrate BoxMOT directly into your Python MOT applications with your custom model.

```python
import cv2
import torch
import numpy as np
from pathlib import Path
from boxmot import BoostTrack
from torchvision.models.detection import (
    fasterrcnn_resnet50_fpn_v2,
    FasterRCNN_ResNet50_FPN_V2_Weights as Weights
)

# Set device
device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

# Load detector with pretrained weights and preprocessing transforms
weights = Weights.DEFAULT
detector = fasterrcnn_resnet50_fpn_v2(weights=weights, box_score_thresh=0.5)
detector.to(device).eval()
transform = weights.transforms()

# Initialize tracker
tracker = BoostTrack(reid_weights=Path('osnet_x0_25_msmt17.pt'), device=device, half=False)

# Start video capture
cap = cv2.VideoCapture(0)

with torch.inference_mode():
    while True:
        success, frame = cap.read()
        if not success:
            break

        # Convert frame to RGB and prepare for detector
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        tensor = torch.from_numpy(rgb).permute(2, 0, 1).to(torch.uint8)
        input_tensor = transform(tensor).to(device)

        # Run detection
        output = detector([input_tensor])[0]
        scores = output['scores'].cpu().numpy()
        keep = scores >= 0.5

        # Prepare detections for tracking
        boxes = output['boxes'][keep].cpu().numpy()
        labels = output['labels'][keep].cpu().numpy()
        filtered_scores = scores[keep]
        detections = np.concatenate([boxes, filtered_scores[:, None], labels[:, None]], axis=1)

        # Update tracker and draw results
        #   INPUT:  M X (x, y, x, y, conf, cls)
        #   OUTPUT: M X (x, y, x, y, id, conf, cls, ind)
        res = tracker.update(detections, frame)
        tracker.plot_results(frame, show_trajectories=True)

        # Show output
        cv2.imshow('BoXMOT + Torchvision', frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

# Clean up
cap.release()
cv2.destroyAllWindows()
```


## 📝 Code Examples & Tutorials

<details>
<summary>Tracking</summary>

```bash
# Different detector models
boxmot track rf-detr-base                        # RF-DETR
boxmot track yolox_s                             # YOLOX  
boxmot track yolo12n                             # YOLO12
boxmot track yolo11n                             # YOLO11
boxmot track yolov10n                            # YOLOv10
boxmot track yolov9c                             # YOLOv9
boxmot track yolov8n                             # YOLOv8 bboxes only
boxmot track yolov8n-seg                         # YOLOv8 + segmentation masks
boxmot track yolov8n-pose                        # YOLOv8 + pose estimation
```

  </details>

<details>
<summary>Tracking methods</summary>

```bash
boxmot track yolov8n osnet_x0_25_msmt17 deepocsort
boxmot track yolov8n osnet_x0_25_msmt17 strongsort
boxmot track yolov8n osnet_x0_25_msmt17 ocsort
boxmot track yolov8n osnet_x0_25_msmt17 bytetrack
boxmot track yolov8n osnet_x0_25_msmt17 botsort
boxmot track yolov8n osnet_x0_25_msmt17 boosttrack
boxmot track yolov8n osnet_x0_25_msmt17 hybridsort
```

</details>

<details>
<summary>Tracking sources</summary>

Tracking can be run on most video formats

```bash
boxmot track yolov8n --source 0                               # webcam
boxmot track yolov8n --source img.jpg                         # image
boxmot track yolov8n --source vid.mp4                         # video
boxmot track yolov8n --source path/                           # directory
boxmot track yolov8n --source path/*.jpg                      # glob
boxmot track yolov8n --source 'https://youtu.be/Zgi9g1ksQHc'  # YouTube
boxmot track yolov8n --source 'rtsp://example.com/media.mp4'  # RTSP, RTMP, HTTP stream
```

</details>

<details>
<summary>Select ReID model</summary>

Some tracking methods combine appearance description and motion in the process of tracking. For those which use appearance, you can choose a ReID model based on your needs from this [ReID model zoo](https://kaiyangzhou.github.io/deep-person-reid/MODEL_ZOO). These models can be further optimized for your needs by the export command.

```bash
boxmot track yolov8n lmbn_n_cuhk03_d botsort --source 0           # lightweight
boxmot track yolov8n osnet_x0_25_market1501 botsort --source 0
boxmot track yolov8n mobilenetv2_x1_4_msmt17 botsort --source 0
boxmot track yolov8n resnet50_msmt17 botsort --source 0
boxmot track yolov8n osnet_x1_0_msmt17 botsort --source 0
boxmot track yolov8n clip_market1501 botsort --source 0           # heavy
boxmot track yolov8n clip_vehicleid botsort --source 0
```

</details>

<details>
<summary>Filter tracked classes</summary>

By default the tracker tracks all MS COCO classes.

If you want to track a subset of the classes that your model predicts, add their corresponding index after the classes flag:

```bash
boxmot track yolov8s --source 0 --classes 16 17  # Track cats and dogs only
```

[Here](https://tech.amikelive.com/node-718/what-object-categories-labels-are-in-coco-dataset/) is a list of all the possible objects that a YOLOv8 model trained on MS COCO can detect. Notice that the indexing for the classes in this repo starts at zero

</details>

<details>
<summary>Evaluation</summary>

Evaluate a combination of detector, tracking method and ReID model on standard MOT dataset or your custom one:

```bash
# reproduce MOT17 README results
boxmot eval yolox_x_MOT17_ablation lmbn_n_duke boosttrack --source MOT17-ablation --verbose 
# MOT20 results
boxmot eval yolox_x_MOT20_ablation lmbn_n_duke boosttrack --source MOT20-ablation --verbose 
# DanceTrack results
boxmot eval yolox_x_dancetrack_ablation lmbn_n_duke boosttrack --source dancetrack-ablation --verbose 
# metrics on custom dataset
boxmot eval yolov8n osnet_x0_25_msmt17 deepocsort --source ./assets/MOT17-mini/train --verbose
```

Add `--gsi` to your command for postprocessing the MOT results by Gaussian smoothed interpolation. Detections and embeddings are stored for the selected YOLO and ReID model respectively. They can then be loaded into any tracking algorithm, avoiding the overhead of repeatedly generating this data.
</details>


<details>
<summary>Hyperparameter Tuning</summary>

We use a fast and elitist multiobjective genetic algorithm for tracker hyperparameter tuning. By default the objectives are: HOTA, MOTA, IDF1.

```bash
# Generate detections and embeddings (saves under ./runs/dets_n_embs)
boxmot generate yolov8n osnet_x0_25_msmt17 --source ./assets/MOT17-mini/train

# Tune parameters for specified tracking method
boxmot tune --yolo-model yolov8n.pt --reid-model osnet_x0_25_msmt17.pt --n-trials 9 --tracking-method botsort --source ./assets/MOT17-mini/train
```

The set of hyperparameters leading to the best HOTA result are written to the tracker's config file.

</details>

<details>
<summary>Export</summary>

We support ReID model export to ONNX, OpenVINO, TorchScript and TensorRT:

```bash
# export to ONNX
boxmot export --weights osnet_x0_25_msmt17.pt --include onnx --device cpu
# export to OpenVINO
boxmot export --weights osnet_x0_25_msmt17.pt --include openvino --device cpu
# export to TensorRT with dynamic input
boxmot export --weights osnet_x0_25_msmt17.pt --include engine --device 0 --dynamic
```

</details>


<div align="center" markdown="1">

| Example Description | Notebook |
|---------------------|----------|
| Torchvision bounding box tracking with BoxMOT | [![Notebook](https://img.shields.io/badge/Notebook-torchvision_det_boxmot.ipynb-blue)](examples/det/torchvision_boxmot.ipynb) |
| Torchvision pose tracking with BoxMOT | [![Notebook](https://img.shields.io/badge/Notebook-torchvision_pose_boxmot.ipynb-blue)](examples/pose/torchvision_boxmot.ipynb) |
| Torchvision segmentation tracking with BoxMOT | [![Notebook](https://img.shields.io/badge/Notebook-torchvision_seg_boxmot.ipynb-blue)](examples/seg/torchvision_boxmot.ipynb) |

</div>

## Contributors

<a href="https://github.com/mikel-brostrom/boxmot/graphs/contributors ">
  <img src="https://contrib.rocks/image?repo=mikel-brostrom/boxmot" />
</a>

## Contact

For BoxMOT bugs and feature requests please visit [GitHub Issues](https://github.com/mikel-brostrom/boxmot/issues).
For business inquiries or professional support requests please send an email to: box-mot@outlook.com
