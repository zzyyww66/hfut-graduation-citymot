# 快速启动

本文是最短启动路径。完整排查和页面验证请看 [CityMOT 毕设演示环境运行手册](citymot-demo-runbook.md)。

## 一键启动

老师现场演示建议直接运行：

```bash
./scripts/demo/start_demo.sh
```

脚本会自动完成：

1. 检查 `.env`，缺失时从 `.env.example` 复制本地演示配置。
2. 检查 14 路演示视频和 JSONL 结果文件。
3. 迁移 PostgreSQL 数据库。
4. 初始化 RBAC 和管理员账号。
5. 启动后端。
6. 恢复 14 路 demo 摄像头 session。
7. 注册 camera 1、2、3 的历史回放录像段。
8. 启动前端。

启动成功后访问：

```text
http://127.0.0.1:5173
```

停止演示时，在脚本终端按 `Ctrl+C`。

如果双击运行时窗口一闪而过，通常是启动前检查失败。查看完整日志：

```bash
cat /tmp/citymot-demo-startup.log
```

## 1. 准备环境

```bash
python3 --version
node --version
npm --version
ffmpeg -version
ffprobe -version
psql --version
```

如果缺少 `uv`：

```bash
pip install uv
```

## 2. 准备配置

```bash
cp .env.example .env
```

确认 `.env` 中数据库为 PostgreSQL：

```bash
CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@127.0.0.1:5432/citymot
```

## 3. 安装依赖

```bash
uv sync --all-extras --all-groups
npm --prefix apps/web install
```

## 4. 初始化数据库

如果本机还没有 `citymot` 数据库：

```bash
sudo -u postgres psql -c "create user citymot with password 'citymot';"
sudo -u postgres psql -c "create database citymot owner citymot;"
```

初始化表结构和管理员账号：

```bash
uv run alembic upgrade head
uv run python -m apps.api.bootstrap.seed_rbac
```

## 5. 准备演示数据

演示数据默认放在：

```text
runtime/demo/results
```

应至少包含：

```text
runtime/demo/results/manifest.json
runtime/demo/results/results/demo-01.jsonl
runtime/demo/results/videos/demo-01.mp4
runtime/demo/results/videos/demo-14.mp4
```

检查：

```bash
uv run python -m scripts.demo.validate_replay_dataset --manifest runtime/demo/results/manifest.json
```

## 6. 启动后端

```bash
uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000
```

后端启动后，在另一个终端恢复 14 路演示 session：

```bash
uv run python -m scripts.demo.seed_demo
```

## 7. 启动前端

```bash
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

打开：

```text
http://127.0.0.1:5173
```

默认本地账号：

```text
admin@citymot.io / change-me-now
```

## 8. 常用页面

- 实时监控：`http://127.0.0.1:5173/realtime`
- 历史分析：`http://127.0.0.1:5173/history`
- 事件查询：`http://127.0.0.1:5173/events`
- 统计分析：`http://127.0.0.1:5173/statistics`

## 9. 重要提醒

每次重启后端后，建议执行一次：

```bash
uv run python -m scripts.demo.seed_demo
```

不要直接删除 camera 1、2、3 的 `stream_sessions` 来清理状态；历史回放会按录像窗口解析对应 session，直接删 session 容易破坏演示数据一致性。
