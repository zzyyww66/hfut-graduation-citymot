# CityMOT: 基于改进 ByteTrack 的城市多目标跟踪监控系统

CityMOT 是一个面向城市监控场景的多目标跟踪与可视化管理系统。本项目以 BoxMOT 为算法工程基础，在 ByteTrack 跟踪框架上改进轨迹生命周期管理策略，并实现了包含实时监控、历史回放、事件查询、统计分析和设备管理的前后端演示系统。

本仓库用于合肥工业大学本科毕业设计项目归档，包含算法实现、系统源码、运行脚本、测试用例和项目文档。

## 项目概述

传统多目标跟踪算法在固定监控场景中容易出现遮挡后 ID 断裂、中心区域误新生、边缘离场判断不准确等问题。本项目在保留 ByteTrack 高低分两阶段关联主干的基础上，引入面向固定机位场景的生命周期约束与空间先验，提升轨迹身份管理的稳定性。

在系统实现层面，项目将改进后的跟踪算法接入 CityMOT 平台，通过本地 14 路视频演示数据复现多摄像头监控流程，支持实时画面查看、历史视频回放、检测框叠加、事件查询和统计可视化。

## 主要内容

| 模块 | 内容 |
| --- | --- |
| 跟踪算法 | 基于 ByteTrack 的生命周期感知改进，包括新生门控、短时恢复、长期身份记忆、边缘离场处理和空间先验 |
| 后端服务 | FastAPI + SQLAlchemy + PostgreSQL，提供认证、设备、实时监控、历史分析、事件、统计和结果查询接口 |
| 前端系统 | React + TypeScript + Vite，提供实时监控、历史分析、事件管理、统计分析和系统状态页面 |
| 演示流程 | 通过 14 路本地 MP4 与预生成分析结果构建可复现的毕业设计演示环境 |

## 功能特性

- 多摄像头实时监控看板
- 主副画面切换与检测框叠加
- 历史录像 HLS 回放
- 历史分析结果版本管理
- 事件规则、事件列表与 CSV 导出
- 行人数量、区域进入、越线、滞留等统计指标
- 空间热力图与轨迹可视化
- 设备、摄像头与模拟边缘节点管理
- 一键启动本地演示环境

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 算法 | BoxMOT、ByteTrack、ReID、YOLO 系列检测器接口 |
| 后端 | Python、FastAPI、SQLAlchemy、Alembic、PostgreSQL |
| 前端 | React、TypeScript、Vite、ECharts、hls.js |
| 视频处理 | ffmpeg、ffprobe、HLS |
| 工程工具 | uv、pytest、npm、Vitest、MkDocs |

## 目录结构

```text
.
├── apps/
│   ├── api/                 # CityMOT 后端服务
│   └── web/                 # CityMOT 前端应用
├── boxmot/                  # BoxMOT 算法库与改进 ByteTrack 实现
├── alembic/                 # 数据库迁移脚本
├── scripts/
│   ├── demo/                # 演示启动与演示数据工具
│   └── dev/                 # 本地开发辅助脚本
├── tests/                   # 算法与系统测试
├── docs/                    # 项目文档
├── project_notes/           # 算法实验记录与答辩材料
└── runtime/                 # 本地运行数据目录，不纳入 Git 管理
```

更详细的目录说明见 [docs/project-structure.md](docs/project-structure.md)。

## 快速运行

### 环境要求

- Python 3.11 或 `pyproject.toml` 支持的 Python 版本
- uv
- Node.js 与 npm
- PostgreSQL
- ffmpeg 与 ffprobe
- 位于 `runtime/demo/results/` 的 14 路演示数据

### 一键启动

在仓库根目录执行：

```bash
./scripts/demo/start_demo.sh
```

脚本会自动完成配置检查、数据库迁移、管理员账号初始化、后端启动、14 路演示摄像头启动、历史回放录像段注册和前端启动。

启动成功后访问：

```text
http://127.0.0.1:5173
```

默认本地演示账号：

```text
admin@citymot.io / change-me-now
```

启动日志位置：

```text
/tmp/citymot-demo-startup.log
/tmp/citymot-backend.log
/tmp/citymot-frontend.log
```

完整运行步骤和故障排查见 [docs/citymot-demo-runbook.md](docs/citymot-demo-runbook.md)。

## 手动启动

首次准备：

```bash
cp .env.example .env
uv sync --all-extras --all-groups
npm --prefix apps/web install
uv run alembic upgrade head
uv run python -m apps.api.bootstrap.seed_rbac
```

启动后端：

```bash
uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000
```

恢复演示摄像头：

```bash
uv run python -m scripts.demo.seed_demo
uv run python -m scripts.demo.register_demo_recordings
```

启动前端：

```bash
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

## 改进 ByteTrack

本项目文档中将当前改进版 ByteTrack 称为 SPL-ByteTrack。代码层面仍复用 BoxMOT 中的 `ByteTrack` 类名，核心文件包括：

- [boxmot/trackers/bytetrack/bytetrack.py](boxmot/trackers/bytetrack/bytetrack.py)
- [boxmot/trackers/bytetrack/spatial_prior.py](boxmot/trackers/bytetrack/spatial_prior.py)
- [boxmot/trackers/bytetrack/basetrack.py](boxmot/trackers/bytetrack/basetrack.py)
- [boxmot/configs/trackers/bytetrack.yaml](boxmot/configs/trackers/bytetrack.yaml)
- [boxmot/configs/trackers/bytetrack_dual_tuned.yaml](boxmot/configs/trackers/bytetrack_dual_tuned.yaml)

算法说明见 [docs/algorithm/spl-bytetrack.md](docs/algorithm/spl-bytetrack.md)。实验记录与答辩材料位于 [project_notes/](project_notes/)。

## 测试

历史回放相关回归测试：

```bash
uv run pytest tests/system/test_history_api.py -k "filters_overlay_to_recording_stream_session or resolves_existing_assets_without_rematerializing"
```

ByteTrack 改进相关单元测试：

```bash
uv run pytest tests/unit/test_trackers.py -k "zombie_reid_global_assignment_prefers_appearance or zombie_reid_gate_blocks_wrong_appearance_rescue"
```

前端测试：

```bash
npm --prefix apps/web test -- --run
```

文档构建：

```bash
uv run mkdocs build --strict
```

## 文档

- [docs/quickstart.md](docs/quickstart.md)：快速启动说明
- [docs/citymot-demo-runbook.md](docs/citymot-demo-runbook.md)：完整演示运行手册
- [docs/system-architecture.md](docs/system-architecture.md)：系统架构说明
- [docs/algorithm/spl-bytetrack.md](docs/algorithm/spl-bytetrack.md)：算法说明
- [docs/github-release-checklist.md](docs/github-release-checklist.md)：发布与资料整理清单
- [docs/upstream-boxmot-readme.md](docs/upstream-boxmot-readme.md)：原始 BoxMOT README 归档

## 来源与许可证

本项目基于 BoxMOT 二次开发，保留原项目许可证和来源说明。BoxMOT 原项目采用 AGPL-3.0 License。本项目的主要工作包括 ByteTrack 生命周期策略改进、CityMOT 后端服务、前端可视化系统和本地演示流程集成。
