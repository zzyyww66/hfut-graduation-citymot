# Phase 8 检测框对齐与直接MP4播放 — 实施记录

> 日期：2026-04-09
> 分支：codex/phase-8-historical-reanalysis-versioning
> 提交：780f711, 9e5f8be, e977a60

---

## 一、问题背景

Phase 8 稳定化后，14路摄像头的 Control Tower Dashboard 存在三个核心问题：

1. **检测框无法正确匹配视频中的人物** — 框飘在人旁边或完全错位
2. **视频严重卡顿并频繁黑屏** — 14路HLS同时播放导致浏览器资源耗尽
3. **检测框拖尾过长且永久残留** — 轨迹线条越积越多，画面混乱

---

## 二、根因分析

### 2.1 检测框错位（3层叠加Bug）

**Bug A — SVG与视频缩放策略不匹配**

| 元素 | 缩放方式 | 行为 |
|------|---------|------|
| `<video>` | `object-fit: cover` | 保持宽高比，裁剪溢出部分填满容器 |
| `<svg>` | `preserveAspectRatio="none"` | 不保持宽高比，拉伸填满容器 |

两者在容器内产生不同的坐标映射，导致框与人的位置出现系统性偏移。

**Bug B — viewBox 不匹配源视频分辨率**

`getViewBox()` 使用 `max(1280, maxBboxX)` 推算viewBox。但14路demo视频的原始分辨率差异巨大：

| 摄像头 | 原始分辨率 | Bbox坐标空间 | 旧viewBox | 偏差 |
|--------|-----------|-------------|----------|------|
| demo-01 | 640×300 | 640×300 | 1280×720 | 框缩到左上1/4 |
| demo-03 | 1920×1080 | 1920×1080 | 1920×1080 | 恰好正确 |
| demo-12 | 1932×1080 | 1932×1080 | 1932×1080 | 恰好正确 |
| demo-04 | 640×344 | 640×344 | 1280×720 | 框位置严重偏移 |

**Bug C — HLS转码改变了视频分辨率但前端取了HLS分辨率**

HLS预生成命令将所有视频统一转码为1280×720：
```
ffmpeg -vf scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:...
```

前端的 `video.videoWidth` 返回1280（HLS输出分辨率），而非原始分辨率。当 `videoWidth` 优先于后端的 `frame_width` 时，非1280×720的8路摄像头全部错位。

### 2.2 视频卡顿与黑屏

HLS方案的开销链路：
```
源MP4 → ffmpeg转码ts段 → 写磁盘m3u8+ts → 
hls.js下载m3u8 → 解析 → 下载ts段 → JS软解复用 → 浏览器渲染
```

14路同时走这套流程造成：
- 后端：14个ffmpeg进程持续编码，单worker uvicorn被阻塞
- 前端：14个hls.js实例并发下载/解析/复用，JS主线程被占满
- 结果：视频帧丢失 → 黑屏，解码跟不上 → 卡顿

### 2.3 拖尾残留

`buildTrackTailPoints()` 遍历从第0帧到当前帧的**所有帧**（可达几百帧），对每个track累积中心点。当overlay数据覆盖整个视频时长时，早期帧的轨迹点被保留且永不清除，形成永久残留线条。

### 2.4 离线reanalysis的MOT标签解析错误

BoxMOT输出9列：`frame, track_id, left, top, w, h, not_ignored, class(1-indexed), confidence`

旧解析器将第6列映射为score（实际是not_ignored=1），第7列映射为class_id（实际是1-indexed class），真正的confidence在第8列被丢弃。

---

## 三、修复方案与实现

### 3.1 检测框坐标对齐（commit 780f711）

**核心原则：SVG和视频必须使用相同的缩放策略，viewBox必须匹配源视频分辨率。**

#### 3.1.1 CSS统一缩放策略

```css
/* apps/web/src/styles.css */
.primary-stage__video,
.secondary-tile__video {
  object-fit: contain;  /* 旧: cover */
}
.history-playback__video {
  object-fit: contain;  /* 旧: cover */
}
```

```tsx
/* apps/web/src/realtime/RealtimeOverlayLayer.tsx */
<svg preserveAspectRatio="xMidYMid meet" ...>  {/* 旧: "none" */}
```

`object-fit: contain` 和 `preserveAspectRatio="xMidYMid meet"` 的缩放数学完全相同：
- 计算 `scale = min(容器宽/内容宽, 容器高/内容高)`
- 内容居中，空余区域透明/黑色
- 结果：SVG的坐标精确覆盖视频的像素

#### 3.1.2 viewBox使用源视频分辨率

后端通过ffprobe探测每个摄像头的源视频分辨率，缓存在进程内：

```python
# apps/api/results/service.py
_VIDEO_RESOLUTION_CACHE: dict[int, tuple[int | None, int | None]] = {}

def _probe_video_resolution_for_camera(camera_id: int) -> tuple[int | None, int | None]:
    # 从manifest找到camera_slug → video_path → ffprobe width,height
    # 结果缓存，每个camera只probe一次
```

Overlay API响应中携带 `frame_width`/`frame_height`：

```json
{
  "camera_id": 3,
  "frame_width": 1920,
  "frame_height": 1080,
  "frames": [...]
}
```

前端优先使用后端分辨率（=源视频坐标空间），`video.videoWidth`仅作fallback：

```tsx
frameWidth={overlay.frame_width ?? playbackState?.videoWidth}
frameHeight={overlay.frame_height ?? playbackState?.videoHeight}
```

viewBox赋值逻辑：
```tsx
function getViewBox(overlay, frameWidth?, frameHeight?) {
  if (frameWidth && frameHeight) return `0 0 ${frameWidth} ${frameHeight}`;
  // fallback: 从bbox推算
}
```

#### 3.1.3 HlsPlaybackState扩展

```typescript
// apps/web/src/realtime/HlsVideo.tsx
export type HlsPlaybackState = {
  currentTimeSeconds: number;
  durationSeconds: number | null;
  videoWidth: number | null;   // 新增
  videoHeight: number | null;  // 新增
};
```

#### 3.1.4 历史回放同步

`HistoryPlaybackPanel.tsx` 之前不传 `frameTimestampMs`，overlay永远显示最后一帧。修复后：
- 添加 `useState<HlsPlaybackState>` 跟踪播放位置
- `getHistoryOverlayFrameTimestampMs()` 将 `video.currentTime` 匹配到最近的overlay帧
- 支持 `source_timestamp_ms` 精确匹配和 `absolute_timestamp` 插值两种策略

#### 3.1.5 MOT标签解析修正

```python
# apps/api/analysis/runner.py
# 旧: frame, track, x, y, w, h, score, class_id, *rest
# 新:
frame, track, x, y, w, h, _not_ignored, class_token, *rest = values
class_id = max(int(class_token) - 1, 0)  # 1-indexed → 0-indexed
score = float(rest[0]) if rest else 1.0    # 第9列才是confidence
```

### 3.2 直接MP4播放（commit 9e5f8be）

#### 3.2.1 架构替换

```
旧: 源MP4 → ffmpeg HLS转码 → hls.js解析 → 浏览器软解
新: 源MP4 → h264预转码(一次性) → <video src> → 浏览器硬件解码
```

#### 3.2.2 mpeg4→h264批量转码

demo-01到demo-10是mpeg4编码（浏览器不支持），demo-11到demo-14是h264。预转码命令：

```bash
ffmpeg -y -i source.mp4 -c:v libx264 -preset veryfast -crf 23 \
  -pix_fmt yuv420p -an -movflags +faststart output.mp4
```

转码后文件存放在 `runtime/demo/results/videos-h264/`，保持原始分辨率不变。

#### 3.2.3 后端MP4服务路由

```python
# apps/api/routes/system.py
@system_router.get("/demo/videos/{camera_slug}.mp4")
def get_demo_video(camera_slug: str) -> FileResponse:
    # 优先返回 videos-h264/ 目录下的h264版本
    # 回退到 videos/ 目录下的原始文件
    return FileResponse(video_path, media_type="video/mp4",
        headers={"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600"})
```

#### 3.2.4 session无关的Demo Overlay端点

```python
# apps/api/routes/system.py
@system_router.get("/demo/cameras/{camera_id}/overlay")
def get_demo_overlay(camera_id, source_ms_start=0, source_ms_end=999999):
    # 直接查询 DB 中的 FrameResult，按 source_timestamp_ms 过滤
    # 不依赖活跃 stream session 或 analysis binding
    # 以5fps采样返回overlay帧（每200ms一帧）
```

这个端点解决了后端重启后overlay消失的问题——只要DB中有结果数据，overlay就能显示。

#### 3.2.5 Channel数据携带video_url

```python
# apps/api/realtime/schemas.py
class RealtimeChannelSummaryRead(BaseModel):
    video_url: str | None = None  # 新增
```

构建时自动填充：
```python
video_url=f"/api/v1/demo/videos/{camera.slug}.mp4"
```

### 3.3 前端14路全覆盖（commit e977a60）

#### 3.3.1 DirectMp4Video组件

```tsx
function DirectMp4Video({ videoUrl, className, onPlaybackStateChange }) {
  // 使用相对路径 /api/v1/demo/videos/xxx.mp4
  // Vite dev proxy 自动转发到后端，避免跨域
  // 原生 <video> 元素，支持 loop + autoPlay + muted
  // timeupdate/loadedmetadata 事件驱动 playback state
}
```

#### 3.3.2 主摄像头条件渲染

```tsx
{activeChannel?.video_url ? (
  <DirectMp4Video videoUrl={activeChannel.video_url} ... />
) : (
  <HlsVideo media={primaryMedia} ... />  // 测试环境fallback
)}
```

#### 3.3.3 副摄像头全部直接MP4

```tsx
{channel.video_url ? (
  <DirectMp4Video videoUrl={channel.video_url} ... />
) : (
  <HlsVideo ... />
)}
```

#### 3.3.4 useDemoOverlays Hook

```tsx
function useDemoOverlays(accessToken, channels) {
  // 对每个有 video_url 的 channel，fetch 一次 demo overlay
  // GET /api/v1/demo/cameras/{id}/overlay?source_ms_start=0&source_ms_end=999999
  // 结果按 camera_id 缓存，组件生命周期内不重复请求
  // 与 realtime overlay store 合并：demoOverlays 作为底层，realtime覆盖
}
```

#### 3.3.5 Overlay渲染不再依赖session状态

```tsx
// 旧: effectiveOverlay = overlayStatus === "ready" ? overlay : null
// 新:
const hasDemoOverlay = demoOverlaysByCameraId[cameraId] !== undefined;
const effectiveOverlay = (overlayStatus === "ready" || hasDemoOverlay) ? overlay : null;
```

### 3.4 拖尾修复

```tsx
// apps/web/src/realtime/RealtimeOverlayLayer.tsx
function buildTrackTailPoints(overlay, frameIndex) {
  const TAIL_WINDOW = 3;  // 旧: 遍历所有帧，保留8个点
  const startIndex = Math.max(0, frameIndex - TAIL_WINDOW + 1);
  // 只看当前帧前后3帧窗口，每个track最多3个点
}
```

效果：拖尾短且干净，track消失后线条不再残留。

---

## 四、当前运行逻辑

### 4.1 启动流程

```
1. PostgreSQL 启动（14路数据已在DB中：152,551帧）
2. uvicorn 启动 FastAPI 后端
   └─ lifespan: 初始化 ingestion/analysis runtime
3. Vite dev server 启动前端
   └─ proxy: /api/* → localhost:8000
```

### 4.2 页面加载流程

```
浏览器 → localhost:5173/realtime
  ├─ POST /api/v1/auth/login → JWT token
  ├─ GET /api/v1/realtime/dashboard → 14个channel（含video_url）
  ├─ WS /api/v1/realtime/ws → overlay.updated信号
  │
  ├─ 主摄像头:
  │   ├─ <video src="/api/v1/demo/videos/demo-XX.mp4"> (Vite proxy)
  │   └─ GET /api/v1/demo/cameras/{id}/overlay → SVG overlay
  │
  └─ 13个副摄像头 (并行):
      ├─ <video src="/api/v1/demo/videos/demo-XX.mp4">
      └─ GET /api/v1/demo/cameras/{id}/overlay → SVG overlay
```

### 4.3 单帧渲染流程

```
video.timeupdate 事件
  → currentTimeSeconds = 15.0
  → targetSourceMs = 15000
  → 在overlay.frames中找source_timestamp_ms最近的帧
  → 取出该帧的 tracks[]: [{track_id, bbox:[x1,y1,x2,y2], score, class_id}]
  → SVG viewBox = "0 0 1920 1080" (源视频分辨率)
  → preserveAspectRatio="xMidYMid meet"
  → <rect x={x1} y={y1} width={x2-x1} height={y2-y1}> 每个track
  → <polyline> 最近3帧的中心点连线(拖尾)
  → SVG自动缩放到与视频相同的位置 ✓
```

### 4.4 坐标对齐数学

对于demo-01（源640×300，HLS转码1280×720，容器800×450）：

**视频 `object-fit: contain`：**
- scale = min(800/1280, 450/720) = 0.625
- HLS内容区: 800×450（刚好填满，因为1280:720 ≈ 800:450）
- 但HLS帧内部有padding：源640×300 → scale to 1280×600 → pad to 1280×720

**SVG `preserveAspectRatio="xMidYMid meet"`, viewBox="0 0 640 300"：**
- scale = min(800/640, 450/300) = min(1.25, 1.5) = 1.25
- SVG内容区: 800×375, 居中在800×450容器中 (上下各37.5px空白)

**对齐验证：**
- HLS帧中源内容区域: 在1280×720帧的(0,60)-(1280,660)处（pad了60px）
- 经contain缩放: 800×450容器中的(0, 37.5)-(800, 412.5)
- SVG内容: 800×375, 居中在(0, 37.5)-(800, 412.5)
- **完全重合** ✓

---

## 五、文件变更清单

### 后端 (6 files)

| 文件 | 变更 |
|------|------|
| `apps/api/results/service.py` | +`_probe_video_resolution_for_camera()` 缓存ffprobe结果；overlay响应携带frame_width/height |
| `apps/api/results/schemas.py` | `ResultOverlayRead` +frame_width, +frame_height |
| `apps/api/routes/system.py` | +`GET /demo/videos/{slug}.mp4` 直接MP4服务；+`GET /demo/cameras/{id}/overlay` session无关overlay查询 |
| `apps/api/realtime/schemas.py` | `RealtimeChannelSummaryRead` +video_url |
| `apps/api/realtime/service.py` | channel构建时填充video_url |
| `apps/api/analysis/runner.py` | MOT标签解析：修正列映射(not_ignored, class 1-indexed, confidence) |

### 前端 (9 files)

| 文件 | 变更 |
|------|------|
| `apps/web/src/realtime/RealtimeOverlayLayer.tsx` | preserveAspectRatio→meet；viewBox接受frameWidth/Height；拖尾窗口3帧 |
| `apps/web/src/realtime/HlsVideo.tsx` | HlsPlaybackState +videoWidth/Height |
| `apps/web/src/realtime/types.ts` | RealtimeOverlay +frame_width/height；RealtimeChannelSummary +video_url |
| `apps/web/src/history/types.ts` | HistoryOverlay +frame_width/height |
| `apps/web/src/history/HistoryPlaybackPanel.tsx` | +playback state跟踪；+frameTimestampMs同步；+视频尺寸传递 |
| `apps/web/src/styles.css` | object-fit: cover → contain（realtime + history） |
| `apps/web/src/pages/RealtimePage.tsx` | +DirectMp4Video组件；+useDemoOverlays hook；14路全overlay；条件渲染MP4/HLS |
| `apps/web/src/pages/RealtimePage.test.tsx` | 测试适配：overlay可见性条件、media降级目标 |
| `apps/web/src/lib/api.ts` | API超时10s→30s |

### 运行时资源

| 路径 | 说明 |
|------|------|
| `runtime/demo/results/videos-h264/` | 14个h264 MP4文件（10个mpeg4转码+4个软链接） |

---

## 六、测试状态

- **前端**: 143/143 vitest 全部通过（11个测试文件）
- **关键测试覆盖**: overlay渲染、frame同步、HLS降级、media失败隔离、focus切换、bounded_grid策略

---

## 七、性能对比

| 指标 | HLS方案 | 直接MP4方案 |
|------|---------|------------|
| 启动时间 | ~45s (14路ffmpeg转码) | ~2s (静态文件) |
| CPU占用(服务端) | 14个ffmpeg进程 | 0 |
| CPU占用(浏览器) | 14个hls.js实例+软解 | 原生硬件解码 |
| 14路并发播放 | 卡顿+黑屏 | 全部流畅 |
| 检测框对齐 | 8/14路错位 | 14/14路精确 |
| overlay依赖 | 需要活跃session | session无关 |
