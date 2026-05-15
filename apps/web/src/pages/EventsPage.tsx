import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  ArrowRight, ChevronDown, CircleDashed, Download, Pencil, Plus, Square, Trash,
} from "lucide-react";

import {
  createRegionRule, deleteRegionRule, downloadTrackEventsCsv,
  getRuleEventCounts, listEventCameras, listRegionRules, queryTrackEvents, updateRegionRule,
} from "../events/eventsApi";
import { RegionEditorOverlay } from "../events/RegionEditorOverlay";
import type { EventCamera, RegionRule, RegionRuleCreate, RuleEventCount, TrackEvent } from "../events/types";
import {
  Alert, Badge, Button, Card, CardBody, CardHeader, Drawer, EmptyState,
  EventTypeChip, EVENT_TYPE_META, Field, IconButton, PageHeader, RelativeTime,
  Select, Skeleton, Tab, TabList, TabPanel, Tabs, TextInput, Textarea,
} from "../ui";
import type { EventTypeKey } from "../ui";
import { EChart } from "../ui/chart/EChart";

import styles from "./EventsPage.module.css";

type Props = { accessToken: string };
type RuleKind = "all" | "region" | "line" | "behavior";
type Direction = "left_to_right" | "right_to_left" | "both";

const ALL_EVENT_TYPES: EventTypeKey[] = [
  "region_entry", "region_exit", "line_crossing", "dwell",
  "wandering", "sudden_running", "panic_dispersal", "abnormal_gathering",
];
const DEMO_STABLE_EVENT_TYPES: EventTypeKey[] = [
  "region_entry", "region_exit", "line_crossing", "dwell",
];

const DEFAULT_POINTS: number[][] = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]];
const DEFAULT_LINE: number[][] = [[0.2, 0.5], [0.8, 0.5]];
const PAGE_SIZE = 50;

type RuleDraft = {
  id?: number; name: string; cameraId: string;
  ruleType: "region" | "line"; points: number[][];
  dwellSeconds: number; direction: Direction; rawJson: string;
};
const EMPTY_DRAFT: RuleDraft = {
  name: "", cameraId: "", ruleType: "region", points: DEFAULT_POINTS,
  dwellSeconds: 5, direction: "both", rawJson: "",
};

// ── helpers ────────────────────────────────────────────────────
function ruleKindOf(r: RegionRule): RuleKind {
  if (r.rule_type === "line") return "line";
  const mode = r.config?.mode ?? r.config?.detector;
  if (typeof mode === "string" && /wander|run|panic|gather|behavior/i.test(mode)) return "behavior";
  return "region";
}
const KIND_ICON: Record<Exclude<RuleKind, "all">, ReactNode> = {
  region: <Square size={14} strokeWidth={2} />,
  line: <ArrowRight size={14} strokeWidth={2} />,
  behavior: <CircleDashed size={14} strokeWidth={2} />,
};
const KIND_LABEL: Record<RuleKind, string> = { all: "全部", region: "区域", line: "越线", behavior: "行为" };

function dirSymbol(d: Direction | string): string {
  return d === "left_to_right" ? "→" : d === "right_to_left" ? "←" : "↔";
}

function Preview({ rule }: { rule: RegionRule }) {
  const points = rule.geometry?.points ?? [];
  const toXY = (p: number[]) => `${(p[0] * 100).toFixed(2)},${(p[1] * 56.25).toFixed(2)}`;
  if (rule.rule_type === "region" && points.length >= 3) {
    return (
      <svg viewBox="0 0 100 56.25" preserveAspectRatio="none">
        <polygon points={points.map(toXY).join(" ")} fill="rgba(79,70,229,0.1)"
          stroke="#4f46e5" strokeWidth="0.6" strokeLinejoin="round" />
        {points.map((p, i) => <circle key={i} cx={p[0] * 100} cy={p[1] * 56.25} r="0.9" fill="#4f46e5" />)}
      </svg>
    );
  }
  if (rule.rule_type === "line" && points.length >= 2) {
    const [p0, p1] = points;
    const mx = ((p0[0] + p1[0]) / 2) * 100, my = ((p0[1] + p1[1]) / 2) * 56.25;
    const dx = (p1[0] - p0[0]) * 100, dy = (p1[1] - p0[1]) * 56.25;
    const len = Math.hypot(dx, dy) || 1, ux = dx / len, uy = dy / len;
    const arrow = [
      [mx + ux * 3, my + uy * 3],
      [mx - ux * 1.5 + uy * 1.5, my - uy * 1.5 - ux * 1.5],
      [mx - ux * 1.5 - uy * 1.5, my - uy * 1.5 + ux * 1.5],
    ].map((q) => q.join(",")).join(" ");
    return (
      <svg viewBox="0 0 100 56.25" preserveAspectRatio="none">
        <line x1={p0[0] * 100} y1={p0[1] * 56.25} x2={p1[0] * 100} y2={p1[1] * 56.25}
          stroke="#f59e0b" strokeWidth="0.8" strokeLinecap="round" />
        <polygon points={arrow} fill="#f59e0b" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 100 56.25" preserveAspectRatio="none">
      <rect x="40" y="20" width="20" height="16" rx="1" fill="none" stroke="#cbd5e1" strokeDasharray="2 2" />
    </svg>
  );
}

function ruleBadges(rule: RegionRule): ReactNode[] {
  const out: ReactNode[] = [];
  const cfg = rule.config ?? {};
  const dwell = cfg.dwell_threshold_seconds ?? cfg.dwell_seconds;
  if (typeof dwell === "number") out.push(<Badge key="dw" tone="warning" variant="soft">阈值 {dwell}s</Badge>);
  if (typeof cfg.direction === "string") out.push(<Badge key="di" tone="primary" variant="soft">{dirSymbol(cfg.direction)}</Badge>);
  const spd = cfg.speed_threshold ?? cfg.velocity_threshold;
  if (typeof spd === "number") out.push(<Badge key="sp" tone="info" variant="soft">速度 {spd}</Badge>);
  const den = cfg.density_threshold ?? cfg.min_count;
  if (typeof den === "number") out.push(<Badge key="de" tone="info" variant="soft">密度 {den}</Badge>);
  return out;
}

function eventSeverity(ev: TrackEvent): "info" | "warning" | "danger" {
  const s = ev.detail?.severity;
  if (s === "warning" || s === "danger" || s === "info") return s;
  return EVENT_TYPE_META[ev.event_type as EventTypeKey]?.severity ?? "info";
}

function eventBadges(ev: TrackEvent): ReactNode[] {
  const d = ev.detail ?? {};
  const out: ReactNode[] = [];
  if (typeof d.dwell_seconds === "number") out.push(<Badge key="dw" tone="warning" variant="soft">滞留 {d.dwell_seconds.toFixed(1)}s</Badge>);
  if (typeof d.direction === "string") out.push(<Badge key="dr" tone="primary" variant="soft">方向 {dirSymbol(d.direction)}</Badge>);
  if (typeof d.velocity === "number") out.push(<Badge key="vl" tone="info" variant="soft">速度 {d.velocity.toFixed(1)}</Badge>);
  if (typeof d.track_count === "number") out.push(<Badge key="tc" tone="neutral" variant="soft">轨迹 {d.track_count}</Badge>);
  if (typeof d.region_name === "string") out.push(<Badge key="rn" tone="neutral" variant="outline">{d.region_name}</Badge>);
  return out;
}

function bucketEvents(events: TrackEvent[], n = 24) {
  const axis: string[] = [];
  const series = new Map<EventTypeKey, number[]>();
  if (!events.length) return { axis, series };
  const ts = events.map((e) => new Date(e.occurred_at).getTime()).sort((a, b) => a - b);
  const [t0, t1] = [ts[0], ts[ts.length - 1]];
  const step = Math.max((t1 - t0) / n, 1);
  for (let i = 0; i < n; i += 1) {
    const t = new Date(t0 + step * i);
    axis.push(step > 3600_000
      ? `${String(t.getMonth() + 1).padStart(2, "0")}/${String(t.getDate()).padStart(2, "0")} ${String(t.getHours()).padStart(2, "0")}:00`
      : `${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`);
  }
  for (const ev of events) {
    const k = ev.event_type as EventTypeKey;
    if (!EVENT_TYPE_META[k]) continue;
    const i = Math.min(n - 1, Math.floor((new Date(ev.occurred_at).getTime() - t0) / step));
    const arr = series.get(k) ?? new Array(n).fill(0);
    arr[i] += 1;
    series.set(k, arr);
  }
  return { axis, series };
}

// ── Segment control ────────────────────────────────────────────
function Segment<T extends string>({ value, onChange, options }: {
  value: T; onChange: (v: T) => void;
  options: { value: T; label: ReactNode }[];
}) {
  return (
    <div className={styles.segment} role="radiogroup">
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
          className={[styles.segmentButton, value === o.value && styles.segmentButtonActive].filter(Boolean).join(" ")}
          onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ── Page ───────────────────────────────────────────────────────
export function EventsPage({ accessToken }: Props) {
  const [tab, setTab] = useState<"rules" | "events">("events");
  const [cameras, setCameras] = useState<EventCamera[]>([]);
  const [rules, setRules] = useState<RegionRule[]>([]);
  const [loadingRules, setLoadingRules] = useState(true);
  const [events, setEvents] = useState<TrackEvent[]>([]);
  const [ruleCounts, setRuleCounts] = useState<RuleEventCount[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [loadingEvents, setLoadingEvents] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [ruleFilterCamera, setRuleFilterCamera] = useState("");
  const [ruleFilterKind, setRuleFilterKind] = useState<RuleKind>("all");

  const [evCameras, setEvCameras] = useState<number[]>([]);
  const [evTypes, setEvTypes] = useState<EventTypeKey[]>(DEMO_STABLE_EVENT_TYPES);
  const [evRuleIds, setEvRuleIds] = useState<number[]>([]);
  const [startAt, setStartAt] = useState("");
  const [endAt, setEndAt] = useState("");
  const [page, setPage] = useState(0);
  const [expanded, setExpanded] = useState<number | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [draft, setDraft] = useState<RuleDraft>(EMPTY_DRAFT);
  const [saving, setSaving] = useState(false);

  const loadRules = useCallback(async () => {
    setLoadingRules(true);
    try {
      setRules(await listRegionRules({}, { accessToken }));
    } catch (e) { setError(e instanceof Error ? e.message : "加载规则失败"); }
    finally { setLoadingRules(false); }
  }, [accessToken]);

  useEffect(() => {
    let cancelled = false;
    listEventCameras({ accessToken }).then((c) => { if (!cancelled) setCameras(c); })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : "加载摄像头失败"); });
    loadRules();
    return () => { cancelled = true; };
  }, [accessToken, loadRules]);

  const visibleRules = useMemo(() => rules.filter((r) => !r.config?.auto_generated), [rules]);
  const filteredRules = useMemo(() => visibleRules.filter((r) =>
    (!ruleFilterCamera || String(r.camera_id) === ruleFilterCamera) &&
    (ruleFilterKind === "all" || ruleKindOf(r) === ruleFilterKind)
  ), [visibleRules, ruleFilterCamera, ruleFilterKind]);

  const handleQuery = useCallback(async () => {
    setError(null);
    setLoadingEvents(true);
    try {
      const [r, counts] = await Promise.all([
        queryTrackEvents({
          cameraIds: evCameras.length ? evCameras : undefined,
          eventTypes: evTypes.length ? evTypes : undefined,
          ruleIds: evRuleIds.length ? evRuleIds : undefined,
          start: startAt || undefined, end: endAt || undefined,
          limit: PAGE_SIZE, offset: page * PAGE_SIZE,
        }, { accessToken }),
        getRuleEventCounts({
          cameraIds: evCameras.length ? evCameras : undefined,
          start: startAt || undefined,
          end: endAt || undefined,
        }, { accessToken }),
      ]);
      setEvents(r.events); setTotalCount(r.total_count);
      setRuleCounts(counts.items);
    } catch (e) { setError(e instanceof Error ? e.message : "查询失败"); }
    finally { setLoadingEvents(false); }
  }, [accessToken, evCameras, evTypes, evRuleIds, startAt, endAt, page]);

  useEffect(() => { if (tab === "events") handleQuery(); }, [tab, handleQuery]);

  const openNew = () => { setDraft({ ...EMPTY_DRAFT, cameraId: cameras[0] ? String(cameras[0].id) : "" }); setDrawerOpen(true); };
  const openEdit = (rule: RegionRule) => {
    const cfg = rule.config ?? {};
    setDraft({
      id: rule.id, name: rule.name, cameraId: String(rule.camera_id),
      ruleType: rule.rule_type, points: rule.geometry?.points ?? DEFAULT_POINTS,
      dwellSeconds: typeof cfg.dwell_threshold_seconds === "number" ? cfg.dwell_threshold_seconds as number : 5,
      direction: typeof cfg.direction === "string" ? cfg.direction as Direction : "both",
      rawJson: "",
    });
    setDrawerOpen(true);
  };

  const handleSave = async () => {
    if (!draft.cameraId || !draft.name) return;
    setSaving(true); setError(null);
    try {
      const cfg: Record<string, unknown> = {};
      if (draft.ruleType === "region") cfg.dwell_threshold_seconds = draft.dwellSeconds;
      else cfg.direction = draft.direction;
      if (draft.rawJson.trim()) {
        try {
          const parsed = JSON.parse(draft.rawJson);
          if (parsed && typeof parsed === "object") Object.assign(cfg, parsed);
        } catch { setError("高级 JSON 解析失败"); setSaving(false); return; }
      }
      const payload: RegionRuleCreate = {
        camera_id: Number(draft.cameraId), name: draft.name, rule_type: draft.ruleType,
        geometry: { points: draft.points }, config: Object.keys(cfg).length ? cfg : null,
      };
      if (draft.id) await updateRegionRule(draft.id,
        { name: payload.name, geometry: payload.geometry, config: payload.config }, { accessToken });
      else await createRegionRule(payload, { accessToken });
      setDrawerOpen(false); setDraft(EMPTY_DRAFT); await loadRules();
    } catch (e) { setError(e instanceof Error ? e.message : "保存规则失败"); }
    finally { setSaving(false); }
  };

  const handleToggle = async (r: RegionRule) => {
    try {
      await updateRegionRule(r.id, { status: r.status === "active" ? "disabled" : "active" }, { accessToken });
      await loadRules();
    } catch (e) { setError(e instanceof Error ? e.message : "更新规则失败"); }
  };
  const handleDelete = async (id: number) => {
    try { await deleteRegionRule(id, { accessToken }); await loadRules(); }
    catch (e) { setError(e instanceof Error ? e.message : "删除规则失败"); }
  };
  const handleExport = async () => {
    try {
      const { blob, fileName } = await downloadTrackEventsCsv({
        cameraIds: evCameras.length ? evCameras : undefined,
        eventTypes: evTypes.length ? evTypes : undefined,
        ruleIds: evRuleIds.length ? evRuleIds : undefined,
        start: startAt || undefined, end: endAt || undefined,
      }, { accessToken });
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = fileName;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (e) {
      setError(e instanceof Error ? e.message : "导出失败");
    }
  };

  const totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
  const draftCamera = cameras.find((c) => c.id === Number(draft.cameraId));

  const chartOption = useMemo(() => {
    const { axis, series } = bucketEvents(events);
    return {
      grid: { left: 40, right: 16, top: 24, bottom: 36, containLabel: true },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      legend: { bottom: 0, itemWidth: 10, itemHeight: 6 },
      xAxis: { type: "category", data: axis, axisLabel: { interval: "auto", fontSize: 10 } },
      yAxis: { type: "value", minInterval: 1 },
      series: Array.from(series.entries()).map(([type, data]) => ({
        name: EVENT_TYPE_META[type].label, type: "bar" as const, stack: "total",
        data, itemStyle: { color: EVENT_TYPE_META[type].color }, barMaxWidth: 14,
      })),
    };
  }, [events]);

  return (
    <section className={styles.page}>
      <PageHeader
        eyebrow="Events" title="事件与规则" description="管理事件规则与检索历史事件"
        actions={<Button variant="primary" leftIcon={<Plus size={14} strokeWidth={2} />} onClick={openNew}>新建规则</Button>}
      />

      {error ? <Alert tone="danger" title="操作出错">{error}</Alert> : null}

      <Tabs>
        <TabList variant="line" aria-label="事件管理">
          <Tab variant="line" active={tab === "rules"} onSelect={() => setTab("rules")} count={visibleRules.length}>规则</Tab>
          <Tab variant="line" active={tab === "events"} onSelect={() => setTab("events")} count={totalCount}>事件</Tab>
        </TabList>

        <TabPanel active={tab === "rules"}>
          <div className={styles.filterBar}>
            <span className={styles.filterLabel}>摄像头</span>
            <Select value={ruleFilterCamera} onChange={(e) => setRuleFilterCamera(e.target.value)} style={{ minWidth: 180 }}>
              <option value="">全部</option>
              {cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
            <span className={styles.filterLabel}>类型</span>
            <Segment<RuleKind> value={ruleFilterKind} onChange={setRuleFilterKind}
              options={(["all", "region", "line", "behavior"] as RuleKind[]).map((k) => ({ value: k, label: KIND_LABEL[k] }))} />
          </div>

          {loadingRules && rules.length === 0 ? (
            <div className={styles.ruleGrid}>
              {Array.from({ length: 3 }).map((_, i) => (
                <Card key={i}><CardBody>
                  <Skeleton height={14} width="60%" />
                  <div style={{ marginTop: 8 }}><Skeleton height={118} radius={6} /></div>
                </CardBody></Card>
              ))}
            </div>
          ) : filteredRules.length === 0 ? (
            <EmptyState icon={<Square size={28} strokeWidth={1.5} />}
              title={rules.length === 0 ? "暂无事件规则" : "没有匹配当前筛选的规则"}
              hint="点击右上角新建规则，或调整摄像头 / 类型筛选"
              action={<Button variant="primary" leftIcon={<Plus size={14} strokeWidth={2} />} onClick={openNew}>新建规则</Button>}
            />
          ) : (
            <div className={styles.ruleGrid}>
              {filteredRules.map((rule) => {
                const cam = cameras.find((c) => c.id === rule.camera_id);
                const kind = ruleKindOf(rule);
                return (
                  <Card key={rule.id}>
                    <CardHeader title={rule.name} sub={cam?.slug ?? `camera#${rule.camera_id}`}
                      actions={
                        <div style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
                          <Badge tone={rule.status === "active" ? "success" : "neutral"} variant="soft" dot>
                            {rule.status === "active" ? "启用" : "禁用"}
                          </Badge>
                          <IconButton icon={<Pencil size={14} strokeWidth={2} />} label="编辑" size="sm" onClick={() => openEdit(rule)} />
                          <IconButton icon={<Trash size={14} strokeWidth={2} />} label="删除" size="sm" variant="danger" onClick={() => handleDelete(rule.id)} />
                        </div>
                      } />
                    <CardBody density="compact">
                      <div className={styles.rulePreview}><Preview rule={rule} /></div>
                      <div className={styles.ruleMeta}>
                        <span className={styles.ruleTypeRow}>{KIND_ICON[kind === "all" ? "region" : kind]}{KIND_LABEL[kind]}</span>
                        {ruleBadges(rule)}
                      </div>
                      <div className={styles.ruleFoot}>
                        <RelativeTime value={rule.updated_at} prefix="更新" />
                        <button type="button" className={styles.segmentButton}
                          onClick={() => handleToggle(rule)} style={{ fontSize: "var(--fs-xs)" }}>
                          {rule.status === "active" ? "停用" : "启用"}
                        </button>
                      </div>
                    </CardBody>
                  </Card>
                );
              })}
            </div>
          )}
        </TabPanel>

        <TabPanel active={tab === "events"}>
          <div className={styles.filterBar}>
            <span className={styles.filterLabel}>摄像头</span>
            <div className={styles.chipStrip}>
              {cameras.length === 0 ? <span style={{ fontSize: "var(--fs-xs)", color: "var(--c-text-3)" }}>未注册</span> :
                cameras.map((c) => {
                  const on = evCameras.includes(c.id);
                  return (
                    <button key={c.id} type="button"
                      className={[styles.cameraChip, on && styles.cameraChipActive].filter(Boolean).join(" ")}
                      onClick={() => { setEvCameras((p) => p.includes(c.id) ? p.filter((v) => v !== c.id) : [...p, c.id]); setPage(0); }}>
                      {c.name}
                    </button>
                  );
                })}
            </div>
            <span className={styles.filterSpacer} />
            <Button variant="subtle" leftIcon={<Download size={14} strokeWidth={2} />} onClick={handleExport}>导出 CSV</Button>
          </div>

          <div className={styles.filterBar}>
            <span className={styles.filterLabel}>事件类型</span>
            <div className={styles.chipStrip}>
              {ALL_EVENT_TYPES.map((t) => {
                const on = evTypes.includes(t);
                const inactive = evTypes.length > 0 && !on;
                return (
                  <button key={t} type="button" aria-pressed={on}
                    className={[styles.chipButton, on && styles.chipButtonActive, inactive && styles.chipInactive].filter(Boolean).join(" ")}
                    onClick={() => { setEvTypes((p) => p.includes(t) ? p.filter((v) => v !== t) : [...p, t]); setPage(0); }}>
                    <EventTypeChip type={t} variant="soft" short />
                  </button>
                );
              })}
            </div>
          </div>

          <div className={styles.filterBar}>
            <span className={styles.filterLabel}>规则</span>
            <div className={styles.chipStrip}>
              {visibleRules.length === 0 ? (
                <span style={{ fontSize: "var(--fs-xs)", color: "var(--c-text-3)" }}>暂无规则</span>
              ) : visibleRules
                .filter((rule) => evCameras.length === 0 || evCameras.includes(rule.camera_id))
                .map((rule) => {
                  const on = evRuleIds.includes(rule.id);
                  const count = ruleCounts.find((item) => item.rule_id === rule.id);
                  return (
                    <button
                      key={rule.id}
                      type="button"
                      className={[styles.ruleChip, on && styles.ruleChipActive].filter(Boolean).join(" ")}
                      onClick={() => { setEvRuleIds((p) => p.includes(rule.id) ? p.filter((v) => v !== rule.id) : [...p, rule.id]); setPage(0); }}
                    >
                      <span>{rule.name}</span>
                      <strong>{count?.event_count ?? 0}</strong>
                    </button>
                  );
                })}
            </div>
          </div>

          <div className={styles.filterBar}>
            <Field label="开始时间"><TextInput type="datetime-local" value={startAt} onChange={(e) => setStartAt(e.target.value)} /></Field>
            <Field label="结束时间"><TextInput type="datetime-local" value={endAt} onChange={(e) => setEndAt(e.target.value)} /></Field>
            <span className={styles.filterSpacer} />
            <Button variant="primary" onClick={() => { setPage(0); handleQuery(); }}>查询</Button>
          </div>

          <Card>
            <CardHeader title="事件时间分布" sub="按事件类型堆叠" />
            <CardBody density="compact">
              {events.length === 0
                ? <EmptyState title="暂无数据" hint="调整筛选条件后再查询" />
                : <EChart option={chartOption} height={220} />}
            </CardBody>
          </Card>

          <Card>
            <CardHeader title="规则触发统计" sub="当前筛选条件下每条规则触发次数" />
            <CardBody density="compact">
              {ruleCounts.length === 0 ? (
                <EmptyState title="暂无规则事件" hint="创建规则后会自动回填当前演示录像窗口。" />
              ) : (
                <ul className={styles.ruleCountList}>
                  {ruleCounts.slice(0, 8).map((item) => (
                    <li key={item.rule_id} className={styles.ruleCountRow}>
                      <span className={styles.ruleCountName}>{item.rule_name}</span>
                      <span className={styles.ruleCountMeta}>轨迹 {item.unique_track_count}</span>
                      <strong>{item.event_count}</strong>
                    </li>
                  ))}
                </ul>
              )}
            </CardBody>
          </Card>

          {loadingEvents && events.length === 0 ? (
            <div className={styles.eventList}>
              {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} height={52} radius={8} />)}
            </div>
          ) : events.length === 0 ? (
            <EmptyState icon={<CircleDashed size={28} strokeWidth={1.5} />}
              title="暂无事件" hint="调整筛选条件或扩大时间范围" />
          ) : (
            <>
              <div className={styles.eventList}>
                {events.map((ev) => {
                  const sev = eventSeverity(ev);
                  const cam = cameras.find((c) => c.id === ev.camera_id);
                  const open = expanded === ev.id;
                  const badges = eventBadges(ev);
                  return (
                    <div key={ev.id} className={styles.eventRow}>
                      <div className={styles.eventLead}>
                        <EventTypeChip type={ev.event_type} variant="icon-only" />
                        <Badge tone={sev} variant="soft">{sev === "danger" ? "高" : sev === "warning" ? "中" : "低"}</Badge>
                      </div>
                      <div className={styles.eventBody}>
                        <span className={styles.eventRule}>
                          {ev.rule_name ?? EVENT_TYPE_META[ev.event_type as EventTypeKey]?.label ?? ev.event_type}
                        </span>
                        <span className={styles.eventSub}>{cam?.slug ?? `camera#${ev.camera_id}`}</span>
                      </div>
                      <div className={styles.eventRight}>
                        <span style={{ fontFamily: "var(--font-mono)" }}>#{ev.track_id}</span>
                        <RelativeTime value={ev.occurred_at} />
                      </div>
                      <button type="button" aria-label={open ? "收起" : "展开"}
                        className={[styles.eventToggle, open && styles.eventToggleOpen].filter(Boolean).join(" ")}
                        onClick={() => setExpanded(open ? null : ev.id)}>
                        <ChevronDown size={16} strokeWidth={2} />
                      </button>
                      {open ? (
                        <div className={styles.eventDetail}>
                          {badges.length > 0 ? badges :
                            <span style={{ fontSize: "var(--fs-xs)", color: "var(--c-text-3)" }}>无结构化字段</span>}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
              <div className={styles.paginationBar}>
                <span>共 {totalCount} 条 · 第 {page + 1} / {totalPages} 页</span>
                <span style={{ display: "inline-flex", gap: 8 }}>
                  <Button variant="subtle" size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>上一页</Button>
                  <Button variant="subtle" size="sm" disabled={page + 1 >= totalPages} onClick={() => setPage(page + 1)}>下一页</Button>
                </span>
              </div>
            </>
          )}
        </TabPanel>
      </Tabs>

      <Drawer open={drawerOpen} onClose={() => setDrawerOpen(false)} width={520}
        title={draft.id ? "编辑规则" : "新建规则"}
        footer={
          <div className={styles.drawerFooter}>
            <Button variant="subtle" onClick={() => setDrawerOpen(false)}>取消</Button>
            <Button variant="primary" onClick={handleSave} loading={saving}
              disabled={!draft.name || !draft.cameraId}>{draft.id ? "保存" : "创建"}</Button>
          </div>
        }>
        <div className={styles.drawerBody}>
          <Field label="规则名称">
            <TextInput value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              placeholder="示例：主入口越线计数" />
          </Field>
          <div className={styles.drawerFormRow}>
            <Field label="摄像头">
              <Select value={draft.cameraId} onChange={(e) => setDraft({ ...draft, cameraId: e.target.value })}>
                <option value="">选择摄像头</option>
                {cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </Select>
            </Field>
            <Field label="规则类型">
              <Segment<"region" | "line"> value={draft.ruleType}
                onChange={(k) => setDraft({ ...draft, ruleType: k, points: k === "region" ? DEFAULT_POINTS : DEFAULT_LINE })}
                options={[
                  { value: "region", label: <><Square size={12} strokeWidth={2} /> 区域</> },
                  { value: "line", label: <><ArrowRight size={12} strokeWidth={2} /> 越线</> },
                ]} />
            </Field>
          </div>

          <Field label="几何">
            {draftCamera ? (
              <RegionEditorOverlay cameraSlug={draftCamera.slug} ruleType={draft.ruleType}
                points={draft.points} onChange={(points) => setDraft((d) => ({ ...d, points }))} />
            ) : <div className={styles.drawerPlaceholder}>选择摄像头后可在预览上绘制</div>}
          </Field>

          {draft.ruleType === "region" ? (
            <Field label={`滞留阈值 ${draft.dwellSeconds}s`}>
              <div className={styles.slider}>
                <input className={styles.sliderRange} type="range" min={1} max={60}
                  value={draft.dwellSeconds}
                  onChange={(e) => setDraft({ ...draft, dwellSeconds: Number(e.target.value) })} />
                <span className={styles.sliderValue}>{draft.dwellSeconds}s</span>
              </div>
            </Field>
          ) : (
            <Field label="通行方向">
              <Segment<Direction> value={draft.direction}
                onChange={(d) => setDraft({ ...draft, direction: d })}
                options={[
                  { value: "left_to_right", label: "→" },
                  { value: "both", label: "↔" },
                  { value: "right_to_left", label: "←" },
                ]} />
            </Field>
          )}

          <details className={styles.advanced}>
            <summary>高级 JSON（工程师覆写）</summary>
            <Textarea rows={4} placeholder='{"speed_threshold": 2.5}'
              value={draft.rawJson}
              onChange={(e) => setDraft({ ...draft, rawJson: e.target.value })} />
          </details>
        </div>
      </Drawer>
    </section>
  );
}
