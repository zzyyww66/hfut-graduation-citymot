# CityMOT 毕设演示环境运行手册

本文档记录当前 `arch-refactor` 分支下，如何用 **PostgreSQL + 本地 MP4 演示数据** 启动 CityMOT 监控系统，并恢复到当前所有页面功能正常的状态。

> 当前验证目录：`/home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor`  
> 后端：`http://127.0.0.1:8000`  
> 前端：`http://127.0.0.1:5173`  
> 登录账号：`admin@citymot.io`  
> 登录密码：`change-me-now`

## 1. 运行原则

本项目演示环境使用以下方案：

- 数据库使用 `PostgreSQL`，不要使用 SQLite。
- 不使用 Docker。
- 不使用 Redis。
- 实时监控页面直接使用本地 14 路 MP4 视频。
- 检测框、轨迹、事件等复用已经导入的分析结果数据。
- 历史分析页面继续走正式录像逻辑，即从 `recording_segments` 查询录像段并生成 HLS 回放。
- 统计分析页面默认使用“全部时间”，避免演示数据超过最近 7 天或 30 天后看不到。

## 2. 前置依赖

需要本机已经安装：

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

## 3. 进入正确分支目录

```bash
cd /home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
```

确认当前目录和分支：

```bash
pwd
git branch --show-current
```

期望工作目录是：

```text
/home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
```

## 4. 检查 `.env`

当前演示环境使用 PostgreSQL，`.env` 至少需要包含这些关键配置：

```bash
CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@127.0.0.1:5432/citymot
CITYMOT_REALTIME_HLS_ROOT=runtime/hls
CITYMOT_RECORDINGS_ROOT=runtime/recordings
CITYMOT_SIMULATED_EDGE_ROOT=runtime/demo/streams
CITYMOT_RESULTS_ROOT=runtime/demo/results
CITYMOT_RESULT_MANIFEST_PATH=runtime/demo/results/manifest.json
CITYMOT_UI_ORIGIN=http://127.0.0.1:5173
CITYMOT_EDGE_INGEST_TOKEN=dev-phase5-edge-token
CITYMOT_AUTH_SECRET_KEY=change-this-local-demo-secret
CITYMOT_BOOTSTRAP_ADMIN_EMAIL=admin@citymot.io
CITYMOT_BOOTSTRAP_ADMIN_PASSWORD=change-me-now
CITYMOT_BOOTSTRAP_ADMIN_NAME=Local Admin
CITYMOT_RECORDING_ENABLED=false
CITYMOT_HLS_PREHEAT_ENABLED=true
CITYMOT_HLS_PREHEAT_CONCURRENCY=4
```

检查命令：

```bash
grep -E 'CITYMOT_DATABASE_URL|CITYMOT_RESULTS_ROOT|CITYMOT_BOOTSTRAP_ADMIN_EMAIL|CITYMOT_RECORDING_ENABLED' .env
```

确认 `CITYMOT_DATABASE_URL` 是 PostgreSQL，不是 SQLite。

## 5. 安装依赖

后端依赖：

```bash
uv sync --all-extras --all-groups
```

前端依赖：

```bash
npm --prefix apps/web install
```

## 6. 准备 PostgreSQL 数据库

确保 PostgreSQL 服务正在运行：

```bash
sudo systemctl start postgresql
```

创建用户和数据库。如果已经存在，可以忽略重复创建报错：

```bash
sudo -u postgres psql -c "create user citymot with password 'citymot';"
sudo -u postgres psql -c "create database citymot owner citymot;"
```

如果需要完全重置数据库，使用下面命令。注意：这会清空当前演示数据。

```bash
sudo -u postgres psql -c "drop database if exists citymot;"
sudo -u postgres psql -c "drop user if exists citymot;"
sudo -u postgres psql -c "create user citymot with password 'citymot';"
sudo -u postgres psql -c "create database citymot owner citymot;"
```

测试连接：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c 'select 1;'
```

## 7. 初始化表结构和管理员账号

执行数据库迁移：

```bash
uv run alembic upgrade head
```

初始化 RBAC、权限和管理员账号：

```bash
uv run python -m apps.api.bootstrap.seed_rbac
```

管理员账号为：

```text
admin@citymot.io / change-me-now
```

## 8. 检查演示数据文件

当前 14 路演示数据应位于：

```text
runtime/demo/results
```

至少需要有：

```bash
ls runtime/demo/results/manifest.json
ls runtime/demo/results/results/demo-01.jsonl
ls runtime/demo/results/videos/demo-01.mp4
ls runtime/demo/results/videos/demo-14.mp4
```

也可以快速检查 14 路视频和结果：

```bash
ls runtime/demo/results/videos/demo-*.mp4 | wc -l
ls runtime/demo/results/results/demo-*.jsonl | wc -l
```

期望两条命令都输出 `14`。

## 9. 启动后端

建议用一个单独终端启动后端：

```bash
cd /home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000
```

验证后端：

```bash
curl http://127.0.0.1:8000/citymot-runtime.json
```

如果看到 JSON 配置，说明后端已启动。

## 10. 启动或恢复 14 路实时演示

后端启动后，在另一个终端执行：

```bash
cd /home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
uv run python -m scripts.demo.seed_demo
```

这个脚本会：

1. 登录管理员账号。
2. 创建或复用 `demo-edge` 边缘节点。
3. 创建或复用 `demo-01` 到 `demo-14` 摄像头。
4. 启动 14 路模拟相机 session。
5. 让实时监控页面可以显示 14 路 MP4 视频和复用的检测框数据。

建议每次后端重启后都执行一次。该脚本是幂等的：已有 camera 会复用，缺失或中断的实时 session 会重新拉起。不要用删除 `stream_sessions` 的方式“清理”实时状态，否则历史页可能还能看，但实时页会掉到部分 running / media unavailable。

完成后可检查：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c \
"select id, slug, name, frame_width, frame_height from cameras order by id;"
```

当前正常状态下，14 路 camera 都有真实分辨率，例如：

```text
demo-01: 640x300
demo-02: 1280x720
demo-03: 1920x1080
demo-04: 640x344
...
```

## 11. 注册历史回放录像段

历史分析页面不直接播放 `runtime/demo/results/videos/*.mp4`，而是走正式录像逻辑：

```text
recording_segments -> HLS playlist -> .ts 分片 -> 前端历史播放器
```

因此需要把 camera 1、2、3 的 MP4 注册为 `recording_segments`。

新建临时脚本：

```bash
cat > /tmp/register_demo_recordings.py <<'PY'
from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path('/home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor')
DB_URL = 'postgresql+psycopg://citymot:citymot@127.0.0.1:5432/citymot'
DATASET_START = datetime(2026, 4, 5, 2, 18, 42, tzinfo=UTC)
CAMERAS = {
    1: 'demo-01',
    2: 'demo-02',
    3: 'demo-03',
}


def probe(video_path: Path) -> tuple[float, int, float]:
    raw = subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=avg_frame_rate,duration,nb_frames',
        '-of', 'json', str(video_path),
    ], text=True)
    stream = json.loads(raw)['streams'][0]
    fps = float(Fraction(stream['avg_frame_rate']))
    duration = float(stream['duration'])
    frame_count = int(stream.get('nb_frames') or round(duration * fps))
    return fps, frame_count, duration


def ensure_frames(video_path: Path, segment_dir: Path) -> None:
    segment_dir.mkdir(parents=True, exist_ok=True)
    if any(segment_dir.glob('frame-*.jpg')):
        return
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(video_path),
        '-q:v', '3',
        str(segment_dir / 'frame-%06d.jpg'),
    ], check=True)


def main() -> None:
    engine = create_engine(DB_URL, future=True)
    with engine.begin() as conn:
        for camera_id, slug in CAMERAS.items():
            video_path = ROOT / 'runtime/demo/results/videos' / f'{slug}.mp4'
            if not video_path.exists():
                raise FileNotFoundError(video_path)
            fps, frame_count, duration = probe(video_path)
            stream_session_id = conn.execute(text('''
                select stream_session_id
                from frame_results
                where camera_id = :camera_id
                group by stream_session_id
                order by count(*) desc, stream_session_id desc
                limit 1
            '''), {'camera_id': camera_id}).scalar_one()
            start_at = DATASET_START
            end_at = start_at + timedelta(seconds=duration)
            segment_dir = ROOT / 'runtime/recordings' / slug / '2026/04/05/02' / str(stream_session_id) / 'segment-000000'
            ensure_frames(video_path, segment_dir)
            actual_frame_count = len(list(segment_dir.glob('frame-*.jpg')))
            if actual_frame_count <= 0:
                raise RuntimeError(f'no frames generated for {slug}')
            metadata = {
                'camera_id': camera_id,
                'stream_session_id': int(stream_session_id),
                'segment_index': 0,
                'start_timestamp': start_at.isoformat(),
                'end_timestamp': end_at.isoformat(),
                'frame_count': actual_frame_count,
                'fps': fps,
                'status': 'finalized',
                'integrity_flag': 'ok',
                'source_video': str(video_path.relative_to(ROOT)),
                'registered_from_demo_mp4': True,
            }
            (segment_dir / 'metadata.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
            conn.execute(text('''
                delete from recording_segments
                where camera_id = :camera_id
                  and stream_session_id = :stream_session_id
                  and segment_index = 0
            '''), {'camera_id': camera_id, 'stream_session_id': int(stream_session_id)})
            conn.execute(text('''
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
            '''), {
                'camera_id': camera_id,
                'stream_session_id': int(stream_session_id),
                'start_timestamp': start_at,
                'end_timestamp': end_at,
                'local_path': str(segment_dir),
                'fps': fps,
                'frame_count': actual_frame_count,
                'duration_seconds': duration,
            })
            print(f'registered camera {camera_id} {slug}: session={stream_session_id}, frames={actual_frame_count}, fps={fps}, duration={duration:.3f}, dir={segment_dir}')


if __name__ == '__main__':
    main()
PY
```

执行注册：

```bash
uv run python /tmp/register_demo_recordings.py
```

检查 `recording_segments`：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c \
"select camera_id, stream_session_id, frame_count, fps, duration_seconds, status, integrity_flag, start_timestamp, end_timestamp from recording_segments where camera_id in (1,2,3) order by camera_id;"
```

正常情况下应看到：

```text
camera 1: finalized / ok
camera 2: finalized / ok
camera 3: finalized / ok
```

## 12. 检查历史录像与 session 绑定

历史页现在会按 `recording_segments` 对应的 `stream_session_id` 查询历史 overlay/coverage。camera 1、2、3 同时存在“录像 session”和“当前实时 session”是正常状态，不需要删除重复 session。

只做只读检查：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c \
"select camera_id, stream_session_id, frame_count, fps, duration_seconds, status, integrity_flag, start_timestamp, end_timestamp from recording_segments where camera_id in (1,2,3) order by camera_id;"
```

再检查 frame_results 中是否存在多 session。多 session 可以存在；历史 workspace 会自动选录像 session，不会把新实时 session 的结果混进历史回放：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c \
"select camera_id, stream_session_id, count(*) from frame_results where camera_id in (1,2,3) group by camera_id, stream_session_id order by camera_id, stream_session_id;"
```

如果 `recording_segments` 没有 camera 1、2、3 的 finalized/ok 记录，重新执行第 11 节的录像注册脚本。

## 13. 启动前端

另开一个终端：

```bash
cd /home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

浏览器打开：

```text
http://127.0.0.1:5173
```

登录：

```text
admin@citymot.io / change-me-now
```

## 14. 页面验证清单

### 14.1 实时监控

打开：

```text
http://127.0.0.1:5173/realtime
```

应看到：

- 14 路视频。
- 主视频正常播放。
- 13 路副视频紧贴主视频下方，不应出现大块空白。
- 检测框可显示。

如果要从接口验证：

```bash
TOKEN=$(curl -sS -X POST 'http://127.0.0.1:8000/api/v1/auth/login' \
  -H 'content-type: application/json' \
  -d '{"email":"admin@citymot.io","password":"change-me-now"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

curl -sS -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/api/v1/realtime/dashboard' \
  | python3 -m json.tool | head -80
```

### 14.2 历史分析

打开：

```text
http://127.0.0.1:5173/history?camera_ids=1&camera_ids=2&camera_ids=3&primary_camera_id=1
```

应看到：

- 主视频 camera 1 可回放。
- 副视频 camera 2、3 可回放。
- 历史页走 HLS/recording_segments 逻辑，不是直接裸播 MP4。

接口验证：

```bash
TOKEN=$(curl -sS -X POST 'http://127.0.0.1:8000/api/v1/auth/login' \
  -H 'content-type: application/json' \
  -d '{"email":"admin@citymot.io","password":"change-me-now"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

curl -sS -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/api/v1/history/workspace?camera_ids=1&camera_ids=2&camera_ids=3&primary_camera_id=1' \
  -o /tmp/history_workspace.json \
  -w 'history_workspace_http=%{http_code} size=%{size_download} time=%{time_total}\n'
```

正常应返回 HTTP `200`。

当前正常状态下，workspace 响应体约 7.6 MB，通常应在前端 30 秒超时前返回。历史媒体请求会复用已生成的 HLS 资源；首次生成后，下面的 playlist 请求应很快返回 `200`：

```bash
python3 - <<'PY'
import json
import urllib.request

workspace = json.load(open('/tmp/history_workspace.json', encoding='utf-8'))
for channel in [workspace['primary_channel'], *workspace['secondary_channels']]:
    url = channel['media']['playlist_url']
    if url.startswith('/api'):
        url = 'http://127.0.0.1:8000' + url
    with urllib.request.urlopen(url, timeout=20) as response:
        body = response.read()
    print(channel['camera_id'], channel['media']['profile'], response.status, len(body))
PY
```

### 14.3 事件查询

打开：

```text
http://127.0.0.1:5173/events
```

应看到：

- 默认进入“事件”页签。
- 能看到事件列表，不是空白。
- 当前演示数据中事件类型包括 `region_entry`、`sudden_running`、`abnormal_gathering` 等。

数据库验证：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c \
"select event_type, count(*), min(occurred_at), max(occurred_at) from track_events group by event_type order by count desc;"
```

应有数千条事件。

### 14.4 统计分析

打开：

```text
http://127.0.0.1:5173/statistics
```

当前正常状态：

- 默认选中“全部时间”。
- camera 1 应显示：
  - 行人总数约 `35`
  - 区域进入约 `35`
  - 轨迹可视化约 `35 条轨迹`
- 空间热力图不应出现可拖动的蓝色竖条/圆点控件。
- camera 1 和 camera 4 的轨迹/热力图不应挤在左上角。

批量检查 14 路轨迹归一化是否正常：

```bash
TOKEN=$(curl -sS -X POST 'http://127.0.0.1:8000/api/v1/auth/login' \
  -H 'content-type: application/json' \
  -d '{"email":"admin@citymot.io","password":"change-me-now"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

python3 - <<'PY' "$TOKEN"
import json, sys, urllib.parse, urllib.request

token = sys.argv[1]
start = '2026-04-04T16:00:00.000Z'
end = '2026-04-24T15:59:59.000Z'
headers = {'Authorization': f'Bearer {token}'}
for cam in range(1, 15):
    url = (
        'http://127.0.0.1:8000/api/v1/events/statistics/trajectories'
        f'?camera_id={cam}&start={urllib.parse.quote(start)}&end={urllib.parse.quote(end)}&limit=80'
    )
    data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=headers)))['trajectories']
    points = [point for track in data for point in track]
    xs = [point['x'] for point in points] or [0]
    ys = [point['y'] for point in points] or [0]
    warn = ' OUT_OF_RANGE' if min(xs) < -0.001 or max(xs) > 1.001 or min(ys) < -0.001 or max(ys) > 1.001 else ''
    print(f'cam{cam:02d} traj={len(data):2d} x={min(xs):.3f}-{max(xs):.3f} y={min(ys):.3f}-{max(ys):.3f}{warn}')
PY
```

正常结果中不应出现 `OUT_OF_RANGE`。

## 15. 当前关键修复点

当前演示状态依赖以下修复：

1. 实时监控布局修复：副视频不再和主视频隔很大空白。
2. 事件查询页默认进入事件列表，打开页面即可看到事件。
3. 统计分析页默认“全部时间”，避免演示数据过期后显示暂无数据。
4. 空间热力图隐藏 ECharts 可拖动 `visualMap` 控件，避免出现蓝色竖条/圆点误导。
5. 统计接口在 `statistics_snapshots` 为空时，从 `track_events` 实时聚合回退。
6. 热力图和轨迹可视化按每路 camera 的真实 `frame_width/frame_height` 归一化，修复 camera 1、4 挤在左上角的问题。
7. 历史分析 camera 1、2、3 注册为 `recording_segments`，走正式录像回放逻辑。
8. 历史 workspace 按录像窗口解析出的 `stream_session_id` 过滤 overlay/coverage，避免新实时 session 污染历史页。
9. 历史 HLS playlist/segment 已存在时直接复用，避免视频回放请求反复触发重物化导致页面一直加载。

## 16. 常见问题

### 16.1 打开页面跳到登录页

登录态过期，重新登录：

```text
admin@citymot.io / change-me-now
```

### 16.2 前端显示 `Invalid credentials`

通常是登录态过期或前端还保存了旧 token。处理方法：

1. 退出登录。
2. 清理浏览器 localStorage，或直接重新打开无痕窗口。
3. 重新登录。

### 16.3 统计分析全是暂无数据

检查是否选中“全部时间”。如果仍为空，检查事件表：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c \
"select count(*), min(occurred_at), max(occurred_at) from track_events;"
```

如果 `count=0`，说明 `scripts.demo.seed_demo` 或分析结果导入没有成功。

### 16.4 历史分析没有视频

先检查 `recording_segments`：

```bash
psql 'postgresql://citymot:citymot@127.0.0.1:5432/citymot' -c \
"select camera_id, stream_session_id, status, integrity_flag, local_path from recording_segments where camera_id in (1,2,3) order by camera_id;"
```

如果没有记录，重新执行第 11 节的录像注册脚本。

如果记录存在但页面一直加载，执行第 14.2 节的 workspace 和 playlist 检查。不要删除 camera 1、2、3 的 `stream_sessions`；后端会自动按录像 session 过滤历史数据。后端刚重启后，先执行一次：

```bash
uv run python -m scripts.demo.seed_demo
```

确认实时 session 恢复后再刷新历史页。

### 16.5 端口被占用

```bash
lsof -ti:8000 | xargs -r kill -9
lsof -ti:5173 | xargs -r kill -9
```

然后重新启动后端和前端。

## 17. 推荐启动顺序汇总

日常已经初始化过数据库和数据后，按这个顺序启动：

终端 1：

```bash
cd /home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
uv run uvicorn apps.api.main:app --host 0.0.0.0 --port 8000
```

终端 2：

```bash
cd /home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
uv run python -m scripts.demo.seed_demo
```

终端 3：

```bash
cd /home/zyw/v2/boxmot_demo2/.worktrees/arch-refactor
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

如果是新数据库或 `recording_segments` 缺失，再执行第 11 节的历史录像注册脚本。日常已有录像注册时不要重复清理 session。

最后检查实时状态：

```bash
TOKEN=$(curl -sS -X POST 'http://127.0.0.1:8000/api/v1/auth/login' \
  -H 'content-type: application/json' \
  -d '{"email":"admin@citymot.io","password":"change-me-now"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

curl -sS -H "Authorization: Bearer $TOKEN" \
  'http://127.0.0.1:8000/api/v1/realtime/dashboard' \
  | python3 -c 'import json,sys; data=json.load(sys.stdin); channels=data["channels"]; print("channels=", len(channels), "running=", sum(c["stream_status"]=="running" for c in channels), "ready=", sum(c["media"]["status"]=="ready" for c in channels))'
```

然后访问：

```text
http://127.0.0.1:5173
```
