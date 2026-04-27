# GitHub 上传检查清单

本文用于把当前分支整理成毕业设计 GitHub 仓库前的最后检查。

## 必须提交到 Git 的内容

- `README.md`
- `docs/`
- `project_notes/`
- `apps/api/`
- `apps/web/`
- `boxmot/`
- `scripts/`
- `tests/`
- `alembic/`
- `.env.example`
- `.env.system.example`
- `pyproject.toml`
- `uv.lock`
- `apps/web/package.json`
- `apps/web/package-lock.json`

## 不要提交到 Git 的内容

- `.env`
- `.venv/`
- `runtime/`
- `apps/web/node_modules/`
- 大型视频数据集
- PostgreSQL 数据库原始文件
- 本地评测输出 `runs/`、`runs_*/`
- 模型权重 `*.pt`、`*.onnx`、`*.engine`
- 浏览器、编辑器和系统缓存

当前 `.gitignore` 已覆盖这些路径。上传前仍建议检查：

```bash
git status --short
git check-ignore -v .env runtime apps/web/node_modules .venv
```

## 演示数据如何提供

`runtime/demo/results/` 默认不进 Git。如果需要别人复现演示，可以单独提供：

```text
runtime/demo/results/manifest.json
runtime/demo/results/results/demo-*.jsonl
runtime/demo/results/videos/demo-*.mp4
```

推荐方式：

- GitHub Release artifact
- 网盘压缩包
- 学校答辩资料包
- 服务器固定下载地址

不要直接把大视频提交到 Git 历史中。

## 数据库如何提供

如果需要保留当前演示数据库状态，可以导出：

```bash
pg_dump -Fc 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -f citymot_demo.dump
```

恢复：

```bash
createdb -O citymot citymot
pg_restore -d 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' citymot_demo.dump
```

注意检查 dump 中是否包含敏感账号、路径或真实摄像头信息。

## 推到独立 GitHub 仓库

在 GitHub 新建空仓库后：

```bash
git remote add github git@github.com:<your-name>/<repo-name>.git
git push github codex/arch-refactor:main
```

如果当前分支已经改名为 `main`：

```bash
git push github main:main
```

## 上传前建议验证

```bash
uv run pytest tests/system/test_history_api.py -k "filters_overlay_to_recording_stream_session or resolves_existing_assets_without_rematerializing"
uv run pytest tests/unit/test_trackers.py -k "zombie_reid_global_assignment_prefers_appearance or zombie_reid_gate_blocks_wrong_appearance_rescue"
npm --prefix apps/web test -- --run
```

如果完整测试太重，至少运行与本次改动相关的测试，并在 README 或提交说明中写清楚哪些没有运行。

## 毕业设计说明建议

在论文或答辩中建议明确区分：

- 算法基础：BoxMOT、ByteTrack、ReID、YOLO 检测器。
- 本项目算法贡献：SPL-ByteTrack 生命周期管理、空间先验、新生门控和恢复策略。
- 工程贡献：CityMOT 前后端系统、14 路演示、历史回放、事件和统计模块。
- 演示数据：本地 MP4 与预生成分析结果，不等同于生产环境实时推理。
