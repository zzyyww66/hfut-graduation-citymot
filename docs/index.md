# CityMOT 文档入口

这里是毕业设计仓库的主要文档入口。历史开发计划、上游 BoxMOT 文档和实验记录仍保留在仓库中，但阅读时建议先从下面几个文档开始。

## 推荐阅读顺序

1. [项目结构说明](project-structure.md)
2. [系统架构说明](system-architecture.md)
3. [SPL-ByteTrack 算法说明](algorithm/spl-bytetrack.md)
4. [快速启动](quickstart.md)
5. [完整演示运行手册](citymot-demo-runbook.md)
6. [GitHub 上传检查清单](github-release-checklist.md)

## 文档分类

| 分类 | 位置 | 说明 |
| --- | --- | --- |
| 项目说明 | `README.md`、`docs/project-structure.md` | 给 GitHub 首页和毕业设计材料使用 |
| 算法说明 | `docs/algorithm/`、`project_notes/` | 改进 ByteTrack 的设计、实验和答辩材料 |
| 系统说明 | `docs/system-architecture.md` | CityMOT 前后端和数据流 |
| 运行手册 | `docs/quickstart.md`、`docs/citymot-demo-runbook.md` | 本地演示启动、页面验证、故障处理 |
| 上游资料 | `docs/upstream-boxmot-readme.md`、`docs/modes/`、`docs/trackers/` | 原 BoxMOT 相关资料 |
| 开发归档 | `docs/superpowers/`、`docs/architecture-health-check.md`、`docs/frontend-redesign-brief.md` | 历史阶段计划和架构体检，保留作过程记录 |

## 重要说明

- `runtime/`、`.env`、数据库数据不会随 Git 上传。
- 当前演示默认使用 PostgreSQL 和本地 MP4 数据，不依赖 Docker 或 Redis。
- 历史分析页面依赖 `recording_segments` 和 HLS 资源，详细排查步骤见运行手册。
