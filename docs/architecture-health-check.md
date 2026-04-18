# 架构体检：frontend-redesign 分支

> 日期：2026-04-18  
> 范围：`apps/api` (FastAPI + SQLAlchemy) 与 `apps/web` (React + TypeScript + Vite) 全栈  
> 目标基线：**稳定支持当前 14 路 demo** —— 实时视频不黑屏、切换顺滑、检测框不掉、历史秒开、回放可靠。  
> 本文件**不涵盖** "32+ 路实时流 / 千万级事件 / 生产化部署"等规模化目标，相关改动（HTTP/2 反代、Redis pub/sub、PG 分区、观测三件套、WebCodecs 瓦片等）留待后续。

---

## 0. 一句话结论

> 功能堆到"14 路能跑"，但前后端同时踩中 **"HTTP/1.1 连接池 + 单 uvicorn worker 40 线程池 + 28 个 `<video>` 同域硬并发"** 三重扼流点。**5 个用户症状其实是同一根因在不同表面的 5 次泄漏。**

- 后端评分：**C−**
- 前端评分：**C−**（UI 组件层 `ui/` `theme/` 单独看是 **A−**）
- 集成工程化：**D**

---

## 1. 症状 → 根因映射

| # | 用户症状 | 根因主链（按贡献度） | 代码证据 |
|---|---|---|---|
| S1 | **14 路只出 5-6 路，其余黑屏** | ① 每相机同时挂 2-3 个 `<video>`（icon + stage + strip），14 路 ≈ 28-42 个元素，撞 Chrome HTTP/1.1 同 origin **6 连接上限**<br>② 单 uvicorn worker + 全 sync 路由，默认 40 线程池被 DB / ffmpeg / 心跳写共用<br>③ 首次 HLS 打开在请求线程里跑 `subprocess.run(ffmpeg libx264)` 阻塞 10-30s | `apps/web/src/pages/RealtimePage.tsx:819,982,1117`<br>`scripts/dev/start_system.sh:25`<br>`apps/api/realtime/direct_media.py:248-319` |
| S2 | **部分通道无检测框** | ① `useDemoOverlays` 去重集合在 fetch 前就 add → 首次失败永不重试；`.catch(()=>{})` 吞错<br>② `useRealtimeOverlayStore` "整表刷" 把慢通道 abort 掉<br>③ `source_ms_end=999999` 写死，超长 loop 后段没框<br>④ `frame_width` 缺失时 SVG viewBox 退回 bbox 最大值 → 框位置错位 | `apps/web/src/pages/RealtimePage.tsx:276-314`<br>`apps/web/src/realtime/useRealtimeOverlayStore.ts:188-255`<br>`apps/web/src/realtime/RealtimeOverlayLayer.tsx:96-114` |
| S3 | **主视频流切换不了** | ① 主舞台无 `key={activeCameraId}`，`DirectMp4Video` 无 pause+removeAttribute+load 显式 reset<br>② **GET `/dashboard` 内部在写 DB**（`PlatformRuntimeEventState` add/delete），focus 切换时 N 倍写放大撞锁<br>③ `HlsVideo.resolveRuntimeUrl` 异步 Promise 与 cleanup 竞态<br>④ focus 状态机 `manual_with_auto_follow` 下 REST 响应覆盖乐观更新 | `apps/web/src/pages/RealtimePage.tsx:981-1017,335-357`<br>`apps/api/realtime/service.py:412-491,1234-1330`<br>`apps/web/src/realtime/HlsVideo.tsx:46-170`<br>`apps/web/src/realtime/useRealtimeDashboard.ts:646-680` |
| S4 | **历史分析打开慢/打不开** | ① `build_history_workspace` 同步路由串行 4 类大查询 × N 路相机<br>② 首次触发 `_probe_video_resolution_for_camera` ffprobe 子进程（14 路冷启最坏 70s）+ `SessionLocal()` 不关闭 → 连接泄漏<br>③ overlay fallback 空窗口时 `distinct` 扫全表<br>④ `frame_results` / `recording_segments` 缺复合索引<br>⑤ SQLite + NullPool 并发写打架<br>⑥ 前端无 lazy/code split，1.7 MB 单 chunk | `apps/api/history/service.py:366-641`<br>`apps/api/results/service.py:58-99,1302-1423`<br>`apps/api/db/session.py:25`<br>`alembic/versions/20260330_0006_*.py:174-237`<br>`apps/web/src/routes.tsx`<br>`apps/web/dist/assets/index-*.js` 1.7 MB |
| S5 | **回放视频失败** | ① 每次首帧同步跑 10-16 次 ffmpeg 把 jpg 压成 .ts，16 把 camera lock 串行，冷启常超 30s<br>② m3u8 里写相对 `/api/v1/...`，dev 下 5173 origin 会去前端 server 取 → 404<br>③ ticket 5 分钟过期 + hls.js 无 `xhrSetup` 不带 Authorization<br>④ 孤儿 `RecordingSegment`（DB 有记录文件已清理）→ 静默 continue → 最终 "unavailable" 503<br>⑤ Range 撞上正在覆盖写的 .ts → MEDIA_ERROR | `apps/api/history/media.py:98-256,494-556`<br>`apps/api/history/service.py:338`<br>`apps/web/src/realtime/HlsVideo.tsx`（无 `xhrSetup`） |

---

## 2. 架构根因（上溯到最上层的单一主链）

```
┌──────────────────────────────────────────────────────────────────────────┐
│                        所有 5 个症状 = 同一根因                            │
│                                                                           │
│  [前端]  每相机 2-3 个 <video> × 14 路 = 28-42 硬并发                      │
│  [协议]  HTTP/1.1 × 同 origin 6 连接上限 × 无反代 × 无 HTTP/2             │
│  [后端]  1 uvicorn worker × 全 sync 路由 × AnyIO 默认 40 线程池           │
│  [资源]  线程池被 GET-写-DB、1s 心跳、subprocess.run(ffmpeg) 串行吃光     │
│  [事件]  进程内 dict event_hub（锁死了"开 workers"这条出路）              │
│  [数据]  每 SessionWorker 自建 engine 池（14 × 30 = 420 连接理论上限）    │
└──────────────────────────────────────────────────────────────────────────┘
        ↓ 所有长连接/重请求挤在同一个扼流点
        ↓ 最先表现：浏览器 6 连接（5-6 路黑屏）
        ↓ 紧接着：线程池打满（切不过去 + 回放超时 + 历史打不开）
        ↓ 最后：请求被 abort（检测框间歇缺失）
```

---

## 3. 架构地图

### 3.1 后端

```
uvicorn (单 worker, --reload) ── FastAPI (仅 CORS, 无 request-id / metrics / tracing)
     │
     ├─ 路由层 apps/api/routes/*  ── 几乎全部 def（同步）
     │   ├── realtime.py         [唯一含 async]  WS + HLS + dashboard
     │   ├── history.py          历史 workspace / media
     │   ├── analysis.py         作业 CRUD + lease
     │   ├── events.py / recordings.py / results.py / devices.py
     │   ├── auth.py / system.py
     │   └── system.py           demo MP4 Range (FileResponse)
     │
     ├─ 业务服务层 apps/api/*：15 个包，service.py 经常 500-1700 行
     │   └─ realtime.service.build_dashboard_snapshot   ← GET 里写 DB
     │
     ├─ lifespan 启动：
     │   ├─ IngestionRuntimeManager      （每相机 1~2 daemon 线程，各自 build_engine）
     │   ├─ AnalysisRuntimeManager       （1 轮询线程，subprocess 调 boxmot CLI）
     │   └─ 无 TaskGroup / 无 graceful shutdown
     │
     ├─ 推送通道：
     │   RealtimeEventHub ── 进程内 dict + asyncio.call_soon_threadsafe
     │   （依赖 redis>=5.2.1 已声明但未使用）
     │
     └─ 数据层：
         ├─ SQLAlchemy 同步 QueuePool(size=10, overflow=20)
         ├─ 每个 SessionWorker 自建 engine（非共享）
         ├─ SQLite(dev) / PostgreSQL(prod) 双模
         └─ alembic 16 个迁移，phase1 → phase9，未 squash
```

### 3.2 前端

```
main.tsx ─► BrowserRouter ─► AuthProvider (Context) ─► AppRoutes
                                                        │
                           AppShell (Outlet) ─► Pages(*)（全部 eager import）
                                                        │
   feature hooks（手写 fetch+retry+abort，三套复制）    │
   ├─ useRealtimeDashboard.ts   （REST snapshot + WS 增量）
   ├─ useRealtimeOverlayStore   （每相机独立 HTTP，"整表刷"）
   ├─ useHistoryWorkspace.ts    （940 行巨型 hook）
   └─ useDemoOverlays           （裸 fetch，不用 apiRequest）
        │
        ▼
   apiRequest (lib/api.ts)  AbortController + timeout ✅，无重试/401刷新/缓存

   渲染路径（RealtimePage.tsx 1467 行）：
     ├─ 左栏 14 × ChannelIconCell      → 14 × DirectMp4Video
     ├─ 中央 1 × 主舞台 <video>         → 1 × DirectMp4Video 或 HlsVideo
     └─ 右条 13 × StripTile             → 13 × DirectMp4Video
     ────────────────────────────────────────
     合计可达 28 个 <video> 元素同时挂载

   bundle：dist/assets/index-*.js 1.7 MB（无 code split，echarts + hls.js + framer-motion 全在首屏）
   memo：全项目 React.memo/memo() 命中数 = 0
```

---

## 4. 分模块评分

### 后端

| 模块 | 分 | 一句话 |
|---|---|---|
| realtime | **D** | 瓶颈中心：sync + GET 写 DB + 首帧 ffmpeg 阻塞三连击 |
| media / HLS | **D−** | ffmpeg 散落、继承耦合（History 直访 Recording 的 `_` 方法），文件系统状态机易不一致 |
| history | **C−** | 每路循环 × 4 次查询 + 请求路径里的 ffmpeg |
| analysis | **C** | lease/heartbeat 设计合理，但 worker 跑在同进程线程 + 每任务 `uv run` 冷启 |
| recordings | **C+** | 录像器落地清晰，但与 ingestion 耦合于同 worker 线程 |
| events / rules | **B−** | 模型与索引齐，分层清晰 |
| auth | **B** | JWT + permission dependency 标准干净 |
| db / 迁移 | **C** | 索引有基础，热表缺复合索引；每 worker 自建 engine；迁移未 squash |

### 前端

| 模块 | 分 | 一句话 |
|---|---|---|
| realtime | **C** | 抽象尚可但实现过载，HlsVideo/OverlayLayer 单看不错，组合起来是性能灾难 |
| recordings | **D** | 没有播放器抽象，强转 realtime types → 回放失败 |
| history | **C−** | 940 行巨型 hook（workspace+export+analysis+track 四件事塞一起）+ 无 code split |
| events | **B−** | API + Region editor 简单直接 |
| devices | **D** | 2347 行单文件，必然内部渲染风暴 |
| lib | **C+** | apiRequest 的 AbortController + timeout 做得对，缺重试/401刷新/缓存 |
| ui | **A−** | tokens → primitives → semantic 三层教科书级分层，全项目最健康 |
| theme | **A** | 仅 tokens + base，职责纯粹 |

---

## 5. Top 问题清单（根因级，按影响面排序）

### P0 — 必须改，否则症状不可能根治

- **P0-1 所有业务路由是 `def`（非 async）** — `apps/api/routes/*` 除 `realtime.py` WS 外全部同步，DB / FileResponse / dashboard 全部跑在 Starlette 默认 40 线程池。
- **P0-2 GET 路由内写 DB** — `realtime.service.build_dashboard_snapshot:412-491` add/delete `PlatformRuntimeEventState`，每个订阅用户都 rebuild。
- **P0-3 首次 HLS 同步 `subprocess.run(ffmpeg libx264)`** — `realtime/direct_media.py:248-319`，14 路冷启直接打穿线程池。
- **P0-4 每个 `_SessionWorker` 自建 engine** — `devices/runtime.py:72-78`，14 路 × pool(10+20) 理论 420 连接；心跳 1s UPDATE。
- **P0-5 `build_history_workspace` 一次请求干完全部** — `history/service.py:366-641`，N 路 × 4 类重查询串行。
- **P0-6 请求路径里跑 ffprobe + session 泄漏** — `results/service.py:58-99` 的 `_probe_video_resolution_for_camera`。
- **P0-7 overlay fallback 空窗口扫全表** — `results/service.py:1302-1423` 的 `query_camera_result_overlay` distinct。
- **P0-8 `frame_results` / `recording_segments` 缺复合索引** — `alembic/versions/20260330_0006_*.py:174-237`。
- **P0-9 每相机 2-3 个 `<video>` 元素** — `apps/web/src/pages/RealtimePage.tsx:819,982,1117`。
- **P0-10 前端无 code split** — `routes.tsx` 全 eager import；无 `manualChunks`。
- **P0-11 `useDemoOverlays` 失败永不重试 + 吞错** — `RealtimePage.tsx:276-314`。
- **P0-12 `useRealtimeOverlayStore` "整表刷" 抖动** — `useRealtimeOverlayStore.ts:188-255`。
- **P0-13 主舞台无 `key={activeCameraId}` + 切换无显式 reset** — `RealtimePage.tsx:981-1017,335-357`。
- **P0-14 回放 HLS 首帧同步 ffmpeg** — `history/media.py:494-556`，16 把 camera lock 串行。
- **P0-15 m3u8 相对 `/api/v1/...` 路径在 dev 下错源** — `history/service.py:338`。

### P1 — 建议改，影响稳定性与可维护性

- **P1-16 无 React Query / Zustand**，三套手写请求管理重复（`useRealtimeDashboard` / `useRealtimeOverlayStore` / `useHistoryWorkspace`）。
- **P1-17 无 `React.memo`，无 `IntersectionObserver`** — 14 路可见性未感知，全部全量重渲。
- **P1-18 `DirectMp4Video` 与 `HlsVideo` 未统一** — `recordings` 强转 `realtime` 类型拼出来。
- **P1-19 `subprocess.run` 全部无 `timeout` + 无并发闸**（`direct_media.py:300`、`analysis/runner.py:402-475`、`history/media.py`）。
- **P1-20 Dashboard 响应未 gzip / 无 ETag** — `main.py` 未挂 `GZipMiddleware`；workspace 典型 100-500KB。
- **P1-21 ticket 5 分钟过期 + 前端不区分 403/404/503** — HlsVideo 静默失败。
- **P1-22 `raw_detections/raw_events` JSON 整块存** — overlay 读放大。
- **P1-23 `list_analysis_result_versions` Python 过滤 + 无分页** — `results/service.py:590-685`。
- **P1-24 `runtime/` 是跨 worktree 符号链接** — 回放路径易失配。
- **P1-25 API 类型手写** — 与后端 OpenAPI 脱节，运行时易崩。

---

## 6. 架构根治路线（合并为一个阶段）

> 本路线覆盖 **14 路 demo 稳定** 的所有必要改造，**不含** 32+ 路/千万事件演进。
> 工作量标注：**S** ≤ 半天；**M** 1-2 天；**L** 3-5 天。

### Phase A：后端并发模型根治（3-4 天，解掉 S1/S3/S4/S5 的主干）

| # | 动作 | 涉及文件 | 工作量 |
|---|---|---|---|
| A1 | 业务路由 `def → async def`，同步 DB 调用统一用 `asyncio.to_thread` 包裹；anyio 默认线程数提到 128 | `apps/api/routes/*` | M |
| A2 | **GET 路由禁写 DB**：把 `build_dashboard_snapshot` 内的 `PlatformRuntimeEventState` add/delete 抽到 ingestion 线程 debounce（5s 聚合）触发 | `realtime/service.py`、新增 `realtime/event_state_writer.py` | M |
| A3 | `_SessionWorker` 统一使用进程级单例 engine（通过 `db/session.py` 导出） | `devices/runtime.py:72-78`、`db/session.py` | S |
| A4 | 心跳 5s 聚合落库（或用内存表），不再每秒 UPDATE | `devices/runtime.py:233-240,538-544` | S |
| A5 | lifespan 后台预热所有 demo 相机的 HLS 预生成（限并发 4），主码流路由变成纯 m3u8 重写 | `bootstrap/` 新增 preheat、`realtime/direct_media.py:248-319` | M |
| A6 | 所有 `subprocess.run` 补 `timeout=` + `Semaphore(4)` 全局并发闸 | `realtime/direct_media.py`、`history/media.py`、`analysis/runner.py` | S |
| A7 | `_probe_video_resolution_for_camera` 启动时预计算写 `cameras.frame_width/height`，修 session 泄漏；请求路径去掉 | `results/service.py:58-99` + 新迁移 | S |
| A8 | 修复 m3u8 子资源路径：让 playlist 返回完整 `scheme://host` 或保证前端同 origin 反代 | `history/service.py:338`、`vite.config.ts` | S |
| A9 | HLS ticket TTL 提到 30 分钟；hls.js 统一 `xhrSetup` 附 Authorization；前端 403/404/503 区分错误态 | `realtime.py`、`apps/web/src/realtime/HlsVideo.tsx` | S |
| A10 | 回放 HLS 预生成：`RecordingSegment.finalized` 时后台 worker 预编码 .ts；请求路径只拼 playlist + ticket | `recordings/` worker、`history/media.py` | M |

### Phase B：数据层根治（1-2 天，解 S4 长尾）

| # | 动作 | 工作量 |
|---|---|---|
| B1 | 新增 alembic 迁移补复合索引：`frame_results(camera_id, analysis_result_version_id, absolute_timestamp)`；`frame_results(analysis_result_version_id, camera_id, source_timestamp_ms)`；`recording_segments(camera_id, status, start_timestamp, end_timestamp)`；`track_events(camera_id, occurred_at)` | S |
| B2 | `query_camera_result_overlay` 去掉空窗口扫全表 fallback，空就返回空；demo 回溯走单独 endpoint | S |
| B3 | `list_analysis_result_versions` 改单条 SQL（`EXISTS` 替代 Python 过滤）+ `limit/offset` 参数化 | S |
| B4 | 在 `main.py` 挂 `GZipMiddleware(minimum_size=1024)` + 给热端点补 ETag | S |
| B5 | `build_history_workspace` 拆成 `GET /history/selection` + `GET /history/cameras/{id}/timeline` + `GET /history/cameras/{id}/overlay` + `GET /history/versions` + `GET /history/recent-jobs` 五个端点 | M |

### Phase C：前端根治（3-4 天，解 S1/S2/S3 + 加速 S4）

| # | 动作 | 工作量 |
|---|---|---|
| C1 | 抽象 `<VideoPlayer>` 统一组件（realtime + history + recordings 共用）；内部 `key=${cameraId}:${profile}:${playlistUrl}` 强制 remount；pause+removeAttribute+load 显式 reset；错误态按 403/404/503 细分 | M |
| C2 | **去重 `<video>` 实例**：icon 列改成"首帧缩略图（canvas 抽帧或后端 thumbnail）"；strip 用 `IntersectionObserver` 懒挂，池化 ≤6 个 `<video>`；主舞台始终 1 个 | M |
| C3 | 引入 **React Query**（或等价物），替换 `useRealtimeDashboard` / `useRealtimeOverlayStore` / `useHistoryWorkspace` 的手写 fetch+retry+abort 循环；WS 消息改为 `queryClient.invalidateQueries` / `setQueryData` patch | M |
| C4 | `useDemoOverlays` 改用 `apiRequest`；重试 + 跟随 WS 清 `fetched`；`source_ms_end` 动态按视频时长 | S |
| C5 | `useRealtimeOverlayStore` 改为 per-camera 独立订阅，加最小刷新间隔 + 防抖；去掉"整表刷" | M |
| C6 | `routes.tsx` 全部 `React.lazy`；`vite.config.ts` 加 `build.rollupOptions.manualChunks`（echarts / hls.js / framer-motion 独立 vendor chunk）；`styles.css` 按页拆 module.css | S |
| C7 | 在 `ChannelTile` / `StripTile` / `EventFeedItem` 上补 `React.memo`；拆 `RealtimePage` / `DevicesPage` / `useHistoryWorkspace` 巨型文件 | M |
| C8 | history 拆分后改为骨架 + 按需并发拉；列表用虚拟滚动（搜索结果面板） | M |
| C9 | 引入 `openapi-typescript` 从 FastAPI 生成 `lib/api.types.ts`，替换手写 types | S |

### Phase D：演示稳定性收尾（半天）

| # | 动作 | 工作量 |
|---|---|---|
| D1 | 结构化日志 + request-id（`structlog` + `asgi-correlation-id`） | S |
| D2 | lifespan 冒烟检查：demo 视频文件存在性、ffmpeg 可用、所有相机 HLS 预热成功 | S |
| D3 | 前端错误边界：全局 ErrorBoundary + realtime/history/recordings 每个页面级 boundary | S |
| D4 | `scripts/demo/start_demo.sh` 改 compose 一键起（已有 `compose.system.yml`） | S |

**合计工作量：Phase A 3-4 天 + Phase B 1-2 天 + Phase C 3-4 天 + Phase D 0.5 天 ≈ 8-11 人日**（串行），实际可并行（后端与前端同时推进）压到 5-7 天。

---

## 7. 明确不在本次范围内（Non-goals）

下列改造**不执行**，仅作为未来演进参考：

- 规模化：32+ 路实时 / 千万级 `frame_results` / 千级并发用户
- 运行时：Nginx/Caddy HTTP/2 反代、CDN、sendfile、对象存储
- 事件总线：Redis pub/sub 替换进程内 `event_hub`（保留 Protocol 抽象以便未来替换）
- 数据库：PostgreSQL 分区表、`raw_detections/raw_events` 规范化或 JSONB+GIN
- 媒体：WebRTC / LL-HLS / server-side mosaic / WebCodecs 瓦片
- 作业调度：Redis Streams / Celery / NATS 替换 DB-polling 的 `AnalysisJob`
- 观测：Prometheus / Loki / tracing 全栈
- 镜像：Dockerfile 多阶段 + `uv sync --extra system` 精简
- 迁移 squash；GPU 常驻 worker 池

---

## 8. 代码位置索引（按模块）

> 所有路径相对 `/home/zyw/v2/boxmot_demo2/.worktrees/frontend-redesign/`

**后端扼流点**
- `apps/api/main.py:24-42` — 仅 CORS，无 GZip / request-id / metrics
- `apps/api/db/session.py:18-35` — NullPool (SQLite) / QueuePool (PG) 双模
- `apps/api/devices/runtime.py:72-78,233-240,538-544` — SessionWorker 自建 engine + 1s 心跳
- `apps/api/realtime/service.py:412-491,1234-1330` — GET 里写 DB
- `apps/api/realtime/direct_media.py:248-319` — 请求线程里 ffmpeg
- `apps/api/realtime/event_hub.py:86-167` — 进程内 dict
- `apps/api/history/service.py:366-641` — workspace 聚合
- `apps/api/history/service.py:338` — m3u8 相对路径 bug
- `apps/api/history/media.py:98-256,494-556` — 历史 HLS ffmpeg 串行
- `apps/api/results/service.py:58-99` — ffprobe 子进程 + session 泄漏
- `apps/api/results/service.py:590-685,1302-1423` — versions JOIN + overlay fallback 扫全表
- `apps/api/analysis/runner.py:402-475` — boxmot CLI 子进程无 timeout
- `apps/api/routes/system.py:212-236` — demo MP4 Range
- `alembic/versions/20260330_0006_phase5_results.py:174-237` — 缺复合索引
- `scripts/dev/start_system.sh:25` — 单 worker + `--reload`

**前端扼流点**
- `apps/web/src/routes.tsx` — 全 eager import
- `apps/web/src/pages/RealtimePage.tsx:276-314` — `useDemoOverlays` 失败吞错
- `apps/web/src/pages/RealtimePage.tsx:335-357` — `DirectMp4Video` 无 reset
- `apps/web/src/pages/RealtimePage.tsx:819,982,1117` — 3 处重复挂 `<video>`
- `apps/web/src/realtime/HlsVideo.tsx:33-173` — 无 `xhrSetup`、异步 url 与 cleanup 竞态
- `apps/web/src/realtime/useRealtimeOverlayStore.ts:108-178,188-255` — 整表刷抖动
- `apps/web/src/realtime/useRealtimeDashboard.ts:646-680` — focus 竞态
- `apps/web/src/history/useHistoryWorkspace.ts:334-466` — 940 行巨型 hook
- `apps/web/src/recordings/HistoryPlaybackPanel.tsx:36-43,217-226` — 强转 realtime types
- `apps/web/vite.config.ts` — 无 manualChunks
- `apps/web/dist/assets/index-*.js` ≈ 1.7 MB — 无 code split

---

## 9. 实施分支

架构根治的全部改动在 worktree：

```
path:    .worktrees/arch-refactor/
branch:  codex/arch-refactor
base:    codex/frontend-redesign @ cc68372
```

实施过程每完成一个 Phase 产生一次可回滚 commit，便于演示验收时按阶段切换对比。

---

*本体检文档由 4 路并行 opus-4.7 agent（实时流 / 历史回放 / 后端整体 / 前端整体）交叉验证合成。每条根因在至少 2 个 agent 的独立分析中被复现。*
