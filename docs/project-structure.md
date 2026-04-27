# 项目结构说明

本仓库由两个来源逐步演进而来：

1. 原始 BoxMOT 多目标跟踪代码。
2. 在 BoxMOT 基础上扩展出的 CityMOT 前后端演示系统。

因此仓库中会同时看到算法库、Web 应用、数据库迁移、运行脚本和实验记录。下面按毕业设计最终项目的视角说明各目录职责。

## 顶层目录

| 路径 | 职责 | 是否核心 |
| --- | --- | --- |
| `boxmot/` | 多目标跟踪算法库，包含改进版 ByteTrack | 是 |
| `apps/api/` | CityMOT 后端服务，FastAPI + SQLAlchemy | 是 |
| `apps/web/` | CityMOT 前端界面，React + TypeScript + Vite | 是 |
| `alembic/` | PostgreSQL 表结构迁移 | 是 |
| `scripts/demo/` | 演示数据校验、规范化、初始化脚本 | 是 |
| `tests/` | 算法和系统测试 | 是 |
| `docs/` | 项目文档、运行手册、架构说明 | 是 |
| `project_notes/` | 算法实验记录和答辩材料 | 是 |
| `runtime/` | 本地演示数据、HLS、录像、缓存 | 否，默认不提交 |
| `assets/`、`examples/` | BoxMOT 示例和小型测试资产 | 辅助 |

## 核心代码路径

### 算法层

- `boxmot/trackers/bytetrack/bytetrack.py`
- `boxmot/trackers/bytetrack/spatial_prior.py`
- `boxmot/configs/trackers/bytetrack.yaml`
- `boxmot/configs/trackers/bytetrack_dual_tuned.yaml`
- `boxmot/engine/evaluator.py`

这些文件体现毕业设计中“改进 ByteTrack 算法”的主要工作。

### 后端层

- `apps/api/main.py`
- `apps/api/routes/`
- `apps/api/devices/`
- `apps/api/realtime/`
- `apps/api/history/`
- `apps/api/results/`
- `apps/api/events/`
- `apps/api/recordings/`

这些文件组成 CityMOT 后端，负责认证、摄像头、实时看板、历史回放、分析结果、事件和统计等功能。

### 前端层

- `apps/web/src/pages/RealtimePage.tsx`
- `apps/web/src/pages/HistoryPage.tsx`
- `apps/web/src/pages/EventsPage.tsx`
- `apps/web/src/pages/StatisticsPage.tsx`
- `apps/web/src/realtime/`
- `apps/web/src/history/`
- `apps/web/src/ui/`

这些文件组成 CityMOT 的主要操作界面。

## Git 管理边界

Git 应该管理：

- 源代码
- 配置模板
- 文档
- 测试
- 数据库迁移
- 小型示例资产

Git 不应该管理：

- `.env`
- `runtime/`
- PostgreSQL 数据库文件或 dump
- 大型视频数据集
- 模型权重和评测输出
- `apps/web/node_modules/`
- `.venv/`

如果要复现当前演示状态，数据库和 `runtime/demo/results/` 需要作为外部资料单独提供。

## 上游 BoxMOT 文件

为了保留来源说明，原始 BoxMOT README 已移动到：

- `docs/upstream-boxmot-readme.md`

原始 BoxMOT 的 CLI / tracker 文档仍保留在：

- `docs/modes/`
- `docs/trackers/`

这些资料主要用于说明算法基础，不是 CityMOT 演示系统的启动入口。
