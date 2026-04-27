# 系统架构说明

CityMOT 的目标是把改进后的多目标跟踪算法接入一个可演示的城市监控平台。当前系统按“算法库 + 后端服务 + 前端界面 + 本地演示数据”组织。

## 总体数据流

```text
本地 MP4 / 模拟摄像头
        |
        v
摄像头 session / 录像段 / 演示 replay 数据
        |
        v
分析结果 FrameResult / TrackObservation / TrackEvent
        |
        +--> 实时监控页面：视频 + overlay + 事件
        +--> 历史分析页面：recording_segments + HLS + overlay
        +--> 事件页面：规则、事件列表、导出
        +--> 统计页面：趋势、热力图、轨迹可视化
```

## 后端

后端位于 `apps/api/`，技术栈为：

- FastAPI
- SQLAlchemy
- Alembic
- PostgreSQL
- JWT 权限认证
- 本地文件系统 HLS / 录像 / 演示数据

主要模块：

| 模块 | 职责 |
| --- | --- |
| `auth` | 登录、JWT、权限依赖 |
| `devices` | 摄像头、边缘节点、stream session |
| `realtime` | 实时看板、WebSocket、HLS ticket |
| `recordings` | 录像段索引和健康状态 |
| `history` | 历史 workspace、HLS 回放、导出、轨迹检索 |
| `results` | 分析结果版本、frame overlay、coverage |
| `events` | 规则、行为事件、统计聚合 |
| `analysis` | 自动分析任务、演示 replay 绑定 |

## 前端

前端位于 `apps/web/`，技术栈为：

- React 18
- TypeScript
- Vite
- ECharts
- hls.js
- lucide-react

主要页面：

| 页面 | 功能 |
| --- | --- |
| `/realtime` | 14 路实时监控、主副视频、检测框、事件栈 |
| `/history` | 多摄像头历史回放、timeline、分析版本、轨迹检索 |
| `/events` | 事件列表、规则管理、CSV 导出 |
| `/statistics` | 趋势、事件分布、空间热力图、轨迹可视化 |
| `/devices` | 边缘节点、摄像头、session 管理 |
| `/system` | 系统和演示数据状态 |

## 算法接入方式

算法层仍保留 BoxMOT 的 CLI、tracker zoo 和评测流程。CityMOT 演示系统主要通过预生成 replay 数据和数据库导入结果来展示 14 路效果：

- `runtime/demo/results/manifest.json`
- `runtime/demo/results/results/demo-*.jsonl`
- `runtime/demo/results/videos/demo-*.mp4`

这种方式适合毕业设计演示，因为它可以稳定复现跟踪框、轨迹和事件，同时避免现场实时跑检测模型带来的 GPU、耗时和环境风险。

## 历史回放设计

历史分析页面不直接播放原始 MP4，而是走正式录像回放逻辑：

1. 查询 `recording_segments` 找到录像段。
2. 根据时间窗口 materialize HLS playlist 和 segment。
3. 通过 ticket URL 给前端播放。
4. overlay 和 coverage 按录像窗口对应的 `stream_session_id` 过滤。

这样可以避免任务重启后多个 stream session 混在一起，解决历史页视频和检测框错位或一直加载的问题。

## 当前演示边界

当前仓库面向单机毕业设计演示，不按生产级平台设计：

- 默认不使用 Docker。
- 默认不使用 Redis。
- 默认 14 路本地 MP4 演示。
- 数据库使用本机 PostgreSQL。
- 大型演示数据放在 `runtime/`，不进入 Git。

如果后续要部署到真实生产环境，还需要补充反向代理、对象存储、任务队列、日志监控、多 worker 协调和数据生命周期管理。
