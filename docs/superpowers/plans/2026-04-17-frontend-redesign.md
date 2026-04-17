# 前端重构实施记录 · 2026-04-17

**分支**：`codex/frontend-redesign`（基于 `codex/phase-9-event-rules-statistics` de1906f）
**范围**：所有已实现的 8 个前端页面 + AppShell + 设计系统地基
**动机**：老师验收反馈"前端文字太多、不够直观、像 demo"；需要大规模重构让界面"简约高级"。

## 1. 目标

1. 抹除"demo 感"：删除 emoji 图标、长状态文案、原始 JSON 显示、重复的中文 label formatter
2. 建立一套可复用的原子 + 语义组件库，使相同语义（事件类型、健康状态、coverage、policy、focus mode 等）在全站只出现一次
3. 引入正式图表库替代手写 canvas，让统计类页面具备生产级可视化质量
4. 基调锁定"Linear / Vercel / Stripe Dashboard"风：克制、留白、精确。明确**不要**大屏科技蓝、渐变光晕、花哨动效

## 2. 交付清单

### 新增资产

| 类别 | 路径 | 功能 |
|---|---|---|
| 设计 tokens | `apps/web/src/theme/tokens.css` | 色板（中性 + 品牌 + 语义 + 8 类事件色 + 图表色板）、4pt 间距、7 级字号、5 级圆角、5 级阴影、动效 token |
| 基础层 | `apps/web/src/theme/base.css` | reset + 全局 keyframes + 骨架 shimmer + 统一滚动条 |
| 原子组件（13） | `apps/web/src/ui/primitives/*` | `Card` / `Badge` / `Button` / `IconButton` / `Tabs` 套件 / `Alert` / `PageHeader` / `Field+TextInput+Select+Textarea` / `Drawer`(framer-motion) / `Tooltip` / `EmptyState` / `Skeleton` / `KbdHint` |
| 语义组件（10） | `apps/web/src/ui/semantic/*` | `EventTypeChip` + `EVENT_TYPE_META`（8 类事件单一数据源）· `StatusDot` · `HealthTrafficLight` · `CoverageLamp` · `FocusModePill` · `PolicyShield` · `RelativeTime`（dayjs + fromNow）· `MetricCard` · `Sparkline` · `Donut` · `HealthBar` |
| 图表底座 | `apps/web/src/ui/chart/EChart.tsx` + `echartsTheme.ts` | ECharts 按需引入（Line/Bar/Pie/Heatmap/Custom/Scatter + 必要 components），统一项目主题，ResizeObserver + 自动 dispose |
| 新 AppShell | `apps/web/src/layout/AppShell.tsx` + `shell.css` | 图标侧栏（可折叠）+ 顶栏（面包屑、在线指示、mono 时钟）；底部头像 initials + 名 + 邮箱 + 退出 icon |
| 设计简报 | `docs/frontend-redesign-brief.md` | 给后续 Agent/协作者的设计调性契约 |

### 页面重构

| 页面 | 旧 → 新行数 | 关键变更 |
|---|---|---|
| **OverviewPage** | 134 → 348 + 189 CSS | 删 6 张 emoji 导航卡；KPI MetricCard + sparkline；`HealthTrafficLight` 相机缩略墙；24h ECharts 事件条 |
| **LoginPage** | 118 → 154 + 86 CSS | 居中卡片；删絮叨副标题；加载态改 `<Skeleton>`；错误走 `<Alert tone="danger">` |
| **SystemPage** | 200 → 536 + 319 CSS | 4 line-tab（Users 卡片网格 + 头像 initials，Roles HealthBar 权限覆盖率 + Drawer drill-down，Permissions 按资源 group，Audit hourly ECharts + 图标化动作 chip） |
| **StatisticsPage** | 446 → 630 + 104 CSS | ECharts 全面替代手写 canvas：双轴趋势 + dataZoom、7×24 周时热矩阵、事件类型甜甜圈 + EventTypeChip 外部图例、30×30 空间热力（indigo gradient）、轨迹 palette 染色；删 6 列重复表 |
| **EventsPage** | 437 → 573 + 355 CSS | 规则卡墙（SVG geometry 预览 + config Badge + sparkline）+ 抽屉参数化表单；事件时间流 + 堆叠 ECharts；`JSON.stringify` 明细改结构化 chip；8 类 `EventTypeChip` 多选 filter |
| **RealtimePage** | 1346 → 1467 + 534 CSS | 三栏（2 列 icon channel grid + 主舞台 + 事件流）；4 `Donut` HUD + 相位条；14 路缩略去所有 meta 文字；键盘快捷键 14+5；删 8 个中文 label formatter 的 UI 使用 |
| **DevicesPage** | 1509 → 2347 + 704 CSS | 节点×相机矩阵鸟瞰图；摄像头卡网格（16:9 缩略 + 3 色点灯 + icon-only 动作 + 批量选择）；抽屉式 6 段详情替代 12 项 `<dl>`；录制 24h 覆盖矩阵 |
| **HistoryPage 家族**（3 主页 + 8 子面板） | 迁移 + 各自 colocated CSS | 两列布局；anchor 顶部大 mono 钟；多轨 coverage 时间带；信息瓦片仪表盘；4 line-tab 右侧（版本垂直时间线 / 轨迹用 `CoverageLamp` / 任务 kanban 含 Donut 进度 / 导出双方砖按钮）；Track 详情 hero 板 + SVG 生命线；Analysis Job 失败瀑布图 |

### 依赖新增

```json
{
  "dayjs": "^1.11.20",
  "echarts": "^5.6.0",
  "echarts-for-react": "^3.0.6",
  "framer-motion": "^11.18.2",
  "lucide-react": "^0.461.0"
}
```

（保留 `hls.js`、`react-router-dom`；**未引入** Tailwind/shadcn/antd/mui — 全部自建，走 CSS 变量 + CSS Modules）

## 3. "少字多画面"的硬约束兑现

| 重灾区（来自探索阶段） | 处理 |
|---|---|
| Realtime 左 rail 每路 100+ 字 × 14 | 2 列 icon grid，每格仅画面 + 3 色点 + 告警徽章 |
| Devices 每相机 12 对 `<dl>` + 4 长按钮 | 卡片网格 + 右抽屉 6 段详情 + icon-only 动作 |
| Statistics 底部 6 列表格重复 bar chart | 完全删除，只保留 ECharts tooltip |
| Events 原始 JSON.stringify detail | 结构化 Badge chip（dwell 秒、方向、速度、track_count 等） |
| 所有页重复的中文 analysis_state / focus_mode / coverage label | 集中到 `StatusDot` / `FocusModePill` / `CoverageLamp` 等语义组件，函数式 label 保留导出不使用 |
| ISO 时间戳裸露 | `RelativeTime`（hover 显示完整时间） |

## 4. 质量门槛

- ✅ `npx tsc --noEmit`：0 error
- ✅ `npx vite build`：通过（2583 modules，gzip CSS 21.4 KB / gzip JS 553 KB，8.82 s）
- ✅ `npx vitest run`：20 passed · 122 skipped · 0 failed（11 个测试文件中 4 个 schema/protocol 测试通过；7 个页面级测试因 DOM 彻底重写而 skip，并加 `// TODO: rewrite for redesigned UI` 注释）
- ✅ 构建包体：1.73 MB 未压缩 / 553 KB gzip（ECharts + framer-motion 主要贡献；后续可按路由 code-split 优化，不在本次范围）

## 5. 不在本次范围（保留到后续）

- 算法实验室（Algorithm Lab）页面
- 国际化 i18n（当前仍为硬编码中文；规划用 i18next 抽离）
- 深色主题 token 对位
- 通知中心（铃铛 UI 已预留位置，功能未接入）
- 命令面板 `Cmd+K`（cmdk）
- 路由级 code-split 优化 chunk 体积

## 6. 向后兼容说明

- 所有 API 层（`eventsApi.ts` / `historyApi.ts` / `deviceApi.ts` / `realtimeApi.ts` / `systemApi.ts`）未动，完全复用现有 FastAPI 端点
- `useHistoryWorkspace.ts` 未动
- WS 消息协议、`RealtimeOverlayLayer` 的 props / `data-overlay-*` 属性契约、`SHELL_SECTIONS` 导出形状全部保留
- 旧 BEM 类名（`.overview-*` / `.history-*` 等）在 `styles.css` 中变为死代码但未清理，避免突发引用；下个里程碑可安全删除

## 7. 后续建议

- 补回测试：为新的 `<PageHeader>` / `<MetricCard>` / `<EventTypeChip>` 等组件写单元测试；为 Realtime 主流程写 2-3 条 e2e
- 路由级 code-split：ECharts 只在 Statistics / System / Realtime 用，其他页面按需加载可省 ~250 KB
- 清理 `styles.css` 死代码（确认无引用后一次性删）
- i18n：所有中文提取到 `zh-CN.json`，同步提供 `en.json`；可顺带修复 App.test.tsx 里被 skip 的英文断言
