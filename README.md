# CityMOT: 基于改进 ByteTrack 的城市多目标跟踪监控系统

本仓库是一个毕业设计项目，主题是把改进后的 ByteTrack 多目标跟踪算法落地到城市监控场景中，形成可演示的前后端系统。项目以 BoxMOT 为算法基础，保留其 tracker、评测和 ReID 能力，并在此基础上实现了：

- `SPL-ByteTrack`：面向固定监控场景的 ByteTrack 改进版本。
- `CityMOT` 后端：FastAPI、PostgreSQL、Alembic、录像索引、历史回放、事件统计。
- `CityMOT` 前端：React、TypeScript、Vite，包含实时监控、历史分析、事件查询、统计分析、设备管理等页面。
- 14 路本地 MP4 演示流程：用本地视频和已导入分析结果复现实验演示。

原始 BoxMOT README 已移到 [docs/upstream-boxmot-readme.md](docs/upstream-boxmot-readme.md)，用于保留上游项目说明和引用关系。

## 项目定位

这个仓库不是单纯的算法脚本，也不是只做界面的 Web demo，而是一个“算法改进 + 工程系统 + 可运行演示”的完整毕业设计实现。

| 层次 | 内容 |
| --- | --- |
| 算法层 | 改进 ByteTrack 生命周期管理，引入空间先验、新生门控、recent-lost 恢复、长期身份恢复等机制 |
| 后端层 | 摄像头、视频流、分析结果、事件规则、历史回放、统计聚合、权限认证 |
| 前端层 | 实时监控、历史分析、事件管理、统计图表、系统状态 |
| 演示层 | 14 路 MP4 本地演示数据，PostgreSQL 数据库，HLS 历史回放 |

## 核心成果

- 在 `boxmot/trackers/bytetrack/` 中完成改进版 ByteTrack 实现。
- 在 `boxmot/configs/trackers/` 中保留多组调优参数。
- 在 `project_notes/` 中保留算法设计、评测对比和答辩材料。
- 在 `apps/api/` 中实现 CityMOT 后端服务。
- 在 `apps/web/` 中实现 CityMOT 前端页面。
- 在 `docs/citymot-demo-runbook.md` 中记录完整演示启动和故障排查流程。

## 目录结构

```text
.
├── apps/
│   ├── api/                 # CityMOT FastAPI 后端
│   └── web/                 # CityMOT React 前端
├── boxmot/                  # BoxMOT 算法库与改进 ByteTrack 实现
├── docs/                    # 项目文档、运行手册、架构说明
├── project_notes/           # 算法实验记录、评测对比、答辩材料
├── scripts/
│   ├── demo/                # 演示数据校验、启动、初始化脚本
│   └── dev/                 # 本地开发辅助脚本
├── tests/                   # 算法、后端、前端相关测试
├── alembic/                 # 数据库迁移
└── runtime/                 # 本地运行数据，默认不提交 Git
```

更详细说明见 [docs/project-structure.md](docs/project-structure.md)。

## 快速启动演示

本地演示依赖：

- Python 3.11 或项目 `pyproject.toml` 支持的版本
- `uv`
- Node.js 和 npm
- PostgreSQL
- ffmpeg / ffprobe
- `runtime/demo/results/` 下的 14 路演示数据

老师现场演示建议直接使用一键脚本：

```bash
./scripts/demo/start_demo.sh
```

脚本会检查演示数据、迁移数据库、初始化管理员账号、启动后端、恢复 14 路演示 session、注册历史回放录像段，并启动前端。启动成功后按 `Ctrl+C` 会同时停止本次脚本拉起的前后端进程。

如果双击运行时窗口一闪而过，通常是环境检查失败；完整启动日志会写到 `/tmp/citymot-demo-startup.log`。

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

后端启动后恢复 14 路演示 session：

```bash
uv run python -m scripts.demo.seed_demo
```

启动前端：

```bash
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

浏览器访问：

```text
http://127.0.0.1:5173
```

默认本地演示账号：

```text
admin@citymot.io / change-me-now
```

完整启动、历史回放修复说明和页面验证清单见 [docs/citymot-demo-runbook.md](docs/citymot-demo-runbook.md)。

## 算法说明

本项目中的改进算法在文档中称为 `SPL-ByteTrack`。代码层面仍然复用 BoxMOT 中的 `ByteTrack` 类名，核心实现在：

- [boxmot/trackers/bytetrack/bytetrack.py](boxmot/trackers/bytetrack/bytetrack.py)
- [boxmot/trackers/bytetrack/spatial_prior.py](boxmot/trackers/bytetrack/spatial_prior.py)
- [boxmot/configs/trackers/bytetrack.yaml](boxmot/configs/trackers/bytetrack.yaml)
- [boxmot/configs/trackers/bytetrack_dual_tuned.yaml](boxmot/configs/trackers/bytetrack_dual_tuned.yaml)

答辩友好的算法说明见 [docs/algorithm/spl-bytetrack.md](docs/algorithm/spl-bytetrack.md)。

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

## 上传 GitHub 前注意事项

不要把这些内容提交到 GitHub：

- `.env`
- `runtime/`
- 数据库 dump 中包含的敏感数据
- 大型数据集、模型权重、实验输出
- `apps/web/node_modules/`

如果要让别人复现演示效果，建议把代码推到 GitHub，把演示数据和数据库备份作为单独压缩包、Release artifact 或网盘资料提供。详见 [docs/github-release-checklist.md](docs/github-release-checklist.md)。

## License 与来源说明

本项目基于 BoxMOT 二次开发。BoxMOT 原项目采用 AGPL-3.0 License，本仓库保留对应 License 文件与上游说明。毕业设计报告中应明确说明算法基础来自 BoxMOT / ByteTrack，本项目贡献集中在改进 ByteTrack 生命周期策略和 CityMOT 全栈演示系统实现。
