# CityMOT 前端重构设计简报（for refactor agents）

Read this first. 所有页面重构 Agent 必须遵守这份口味规范，避免走偏。

---

## 0. 仓库位置 & 既有资产

- 工作目录：`/home/zyw/v2/boxmot_demo2/.worktrees/frontend-redesign`
- 前端根：`apps/web/`
- 已到位的设计系统：
  - `apps/web/src/theme/tokens.css`（CSS 变量 token 单一来源）
  - `apps/web/src/theme/base.css`（reset + 全局 keyframes）
  - `apps/web/src/ui/ui.css`（所有 `.ds-*` 组件样式）
  - `apps/web/src/ui/index.ts`（原子 + 语义组件导出口）
  - `apps/web/src/ui/chart/EChart.tsx`（ECharts 统一包装，已注册柱/线/饼/热力/自定义/散点 + 必要组件）
  - `apps/web/src/ui/chart/echartsTheme.ts`（图表主题、色板）
- 新 AppShell 已完成：`apps/web/src/layout/AppShell.tsx`（顶栏 + 图标侧栏 + 可折叠）

### 可用组件清单（均从 `../../ui` 导入）

**原子**：`Card / CardHeader / CardBody`、`Badge`、`Button / IconButton`、`Tabs / TabList / Tab / TabPanel`、`Alert`、`PageHeader`、`Field / TextInput / Select / Textarea`、`Drawer`、`Tooltip`、`EmptyState`、`Skeleton`、`KbdHint`。

**语义（根治"字海"）**：
- `EventTypeChip` + `EVENT_TYPE_META`：8 类事件的图标+色+中英标签，**所有地方的事件类型只能用这个**
- `StatusDot`：状态灯 tone=neutral|primary|success|warning|danger|info|muted，可 pulse
- `HealthTrafficLight`：三段仪表（stream/recording/analysis），每段 on|off|warn|error
- `CoverageLamp`：ok|empty|degraded|incomplete|missing|unknown
- `FocusModePill`：manual_locked|manual_follow|auto|syncing
- `PolicyShield`：full|bounded|focus|sync（publication_policy）
- `RelativeTime`：自动刷新的 xx 前；title 给完整 ISO；staleAfterMs 可触发黄色
- `MetricCard`：KPI + 单位 + Δ% + sparkline（首选 KPI 卡）
- `Sparkline`：SVG 迷你折线
- `Donut`：环形进度 0..1
- `HealthBar`：多段健康条（segments）

**图表**：`EChart`（传 option 即可，已注入我们的主题）

---

## 1. 设计调性（非常重要）

用户原话：**"前端不要做得像 AI 的风格，不要过于夸张，简约高级最好。"**

参考坐标：
- **Linear / Vercel / Stripe Dashboard / Notion**（克制、留白、精确）
- **不要**：大屏科技蓝边框、渐变描边、发光粒子、全屏飞线、电子仪表盘装饰、DataV 式装饰条
- **不要**：花哨动效（弹簧过度、全屏 transition、背景视频）
- **不要**：过量 emoji 图标（全部用 lucide）
- **不要**：粗字重 + 强烈阴影组合的"重卡片"，要薄边 + 轻阴影

视觉关键字：**quiet confidence / refined utility / premium typography / restrained color**。

### 色彩纪律
- 页面 95% 是中性色（白 + 灰阶）
- 主色 `--c-primary` (#4f46e5 indigo) 只用在：激活导航、主按钮、关键链接、品牌强调
- 状态色只在需要语义时出现（告警、错误、健康）
- **禁止**：多主色同屏、背景渐变、阴影 > --sh-md 用于装饰
- 图表色板：用 `chartPalette`，默认 6-8 色按序

### 间距与密度
- 4pt 栅格（--sp-1..16），不要出现 13px / 22px 这类非档位值
- 卡片 padding 默认 20-24px，密集排版用 compact/dense
- 表格默认不开边框，靠 zebra 和 hairline
- 页面级上下用 `--sp-6`，卡片间距 `--sp-4`

### 字体
- body `--fs-base` (14px)，数字用 `font-variant-numeric: tabular-nums`（已全局开）
- KPI 用 `--fs-xl` (28px)；hero 用 `--fs-2xl` (40px)
- 不要用 >40px 的巨字
- 绝不使用 `letter-spacing` 让中文撑开

### 动效
- 默认不加动画；只在"状态变化/新数据到达/页面切换"加
- framer-motion 过渡 180-240ms cubic-bezier(0.22, 1, 0.36, 1)
- 尊重 `prefers-reduced-motion`
- **禁止**：常驻 pulse、循环光晕、扫描线（Realtime 严重警报可以有 blink，但仅此一处）

---

## 2. "少字多画面"的硬约束

1. 相同枚举（event_type、analysis_state、coverage、policy、focus mode）**只能**通过上面的语义组件展示，不得再写一遍 switch 文案
2. 长中文状态（例："叠加层就绪"、"分析进行中"、"仅视频（降级）"）→ 用 `StatusDot + label="状态"` 或 `Badge tone + 2字` 或 `HealthTrafficLight` 替换
3. "上次更新：2025-04-17T08:32:45Z" → `<RelativeTime value={...} />`
4. 原始 JSON detail → 拆成结构化 chip 或图标值对，不展示 raw string
5. 描述段落（emoji + 标题 + 一句话）→ 只留标题，描述放 Tooltip
6. 数字列表 4+ 个并排 → 用 MetricCard 或 3×1 KPI 行
7. 表格 >6 列 → 隐藏次要列到 drawer / hover
8. Empty state 用 `<EmptyState>` 带小插画（Lucide 大图标）
9. button label > 8 字 → 换 icon + tooltip，或 icon + 2 字

---

## 3. 数据契约（已有后端）

### WebSocket `/api/realtime/ws`
消息 type：`focus.updated`、`dashboard.snapshot.refreshed`、`channel.updated`、`event.created`、`track_event.created`、`overlay.updated`、`media.status.changed`。`channel.updated` 带 `latest_detection_count / latest_track_count / latest_event_count / latest_event_breakdown: {type: count}` 等计数。

### 事件 & 统计（apps/web/src/events/eventsApi.ts）
- `listRegionRules({cameraId}) → RegionRule[]`
- `queryTrackEvents({cameraIds, eventTypes, ruleIds, start, end, limit, offset}) → {events[], total_count}`
- `getTrafficTrend({cameraId, start, end, bucketType="hourly"}) → {snapshots[]}` snapshots.bucket_start/pedestrian_count/region_entry_count/line_crossing_count/dwell_event_count/total_event_count/avg_dwell_seconds
- `getCameraStatisticsSummary({cameraId,start,end}) → scalar counters`
- `getHeatmap({cameraId,start,end}) → {grid: 30×30 [0..1]}`
- `getTrajectories({cameraId,start,end,limit}) → {trajectories: [{x,y}[]]}` (0..1 normalized)
- `exportTrackEventsCsvUrl(...)`
- 事件类型：`region_entry | region_exit | line_crossing | dwell | wandering | sudden_running | panic_dispersal | abnormal_gathering`
- 规则类型：`region`（geometry.points polygon ≥3 in [0,1]）或 `line`（2 点）

### 历史回放（apps/web/src/history/historyApi.ts）
保持既有 signature；时间轴 kind: recording_coverage|recording_gap|recording_degraded|result_coverage|result_gap

### 设备（apps/web/src/devices/deviceApi.ts）
保持既有 signature

### 系统（apps/web/src/system/）
用户、角色、权限、审计日志。保持既有 signature

---

## 4. 测试策略（给 Agent 的明确授权）

- **允许**删改所有 `.test.tsx` 中依赖 DOM 文案或 BEM 类名的断言
- **保留**：`data-testid` 若仍适用；API schema 契约测试；`RealtimeOverlayLayer.test.tsx` 中 `aria-label` / `data-overlay-*`
- 如果某测试全量失效，直接 `describe.skip` 并写 `TODO: rewrite for redesigned UI` 注释
- 不要花时间重写超过 100 行的页面测试 — 跳过比误对齐更安全

---

## 5. 不在本次范围

- 算法实验室页面（Algorithm Lab）
- 国际化（i18n）
- 深色模式
- 通知中心、命令面板（cmd+K）
- 新后端字段/endpoint

---

## 6. 交付质量门槛

- `npm run build` 通过（tsc + vite build）
- 新页面使用 `PageHeader`，不再写内联的 eyebrow+title
- 不引入新的 BEM 类名前缀（页面级样式只能是 CSS-in-JS 少量样式或 colocated `.module.css` / 顶部 style 块）
- 不再直接 hardcode 颜色字符串 — 一律走 var(--c-*) / chartPalette
- Lucide 图标 `strokeWidth` 1.8 / 2.0 / 2.2 三档，size 12/14/16/18；不要 24+
