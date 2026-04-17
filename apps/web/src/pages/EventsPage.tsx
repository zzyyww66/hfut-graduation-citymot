import { useCallback, useEffect, useState } from "react";
import { listCameras } from "../devices/deviceApi";
import type { Camera } from "../devices/types";
import {
  createRegionRule,
  deleteRegionRule,
  listRegionRules,
  queryTrackEvents,
  updateRegionRule,
} from "../events/eventsApi";
import { RegionEditorOverlay } from "../events/RegionEditorOverlay";
import type {
  RegionRule,
  RegionRuleCreate,
  TrackEvent,
} from "../events/types";

type EventsPageProps = { accessToken: string };

const EVENT_TYPE_LABELS: Record<string, string> = {
  region_entry: "区域进入",
  region_exit: "区域离开",
  line_crossing: "越线",
  dwell: "滞留",
  wandering: "徘徊",
  sudden_running: "突然奔跑",
  panic_dispersal: "恐慌逃窜",
  abnormal_gathering: "异常聚集",
};

const ALL_EVENT_TYPES = [
  "region_entry", "region_exit", "line_crossing", "dwell",
  "wandering", "sudden_running", "panic_dispersal", "abnormal_gathering",
];

export function EventsPage({ accessToken }: EventsPageProps) {
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [rules, setRules] = useState<RegionRule[]>([]);
  const [events, setEvents] = useState<TrackEvent[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [filterCameraId, setFilterCameraId] = useState<string>("");
  const [filterEventTypes, setFilterEventTypes] = useState<string[]>([]);
  const [filterStart, setFilterStart] = useState("");
  const [filterEnd, setFilterEnd] = useState("");
  const [page, setPage] = useState(0);
  const pageSize = 50;

  // Rule form
  const [showRuleForm, setShowRuleForm] = useState(false);
  const [ruleName, setRuleName] = useState("");
  const [ruleCameraId, setRuleCameraId] = useState<string>("");
  const [ruleType, setRuleType] = useState<"region" | "line">("region");
  const [editorPoints, setEditorPoints] = useState<number[][]>([[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]);
  const [ruleConfig, setRuleConfig] = useState('{}');
  const [showRules, setShowRules] = useState(true);
  const [advancedMode, setAdvancedMode] = useState(false);
  const [ruleGeometryJson, setRuleGeometryJson] = useState('');

  const selectedCameraSlug = cameras.find((c) => c.id === Number(ruleCameraId))?.slug ?? null;

  const loadRules = useCallback(async () => {
    try {
      const r = await listRegionRules({}, { accessToken });
      setRules(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载规则失败");
    }
  }, [accessToken]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const c = await listCameras({ accessToken });
        if (!cancelled) setCameras(c);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "加载摄像头失败");
      }
    }
    load();
    loadRules();
    return () => { cancelled = true; };
  }, [accessToken, loadRules]);

  const handleQuery = useCallback(async () => {
    setError(null);
    try {
      const result = await queryTrackEvents(
        {
          cameraIds: filterCameraId ? [Number(filterCameraId)] : undefined,
          eventTypes: filterEventTypes.length ? filterEventTypes : undefined,
          start: filterStart || undefined,
          end: filterEnd || undefined,
          limit: pageSize,
          offset: page * pageSize,
        },
        { accessToken },
      );
      setEvents(result.events);
      setTotalCount(result.total_count);
    } catch (e) {
      setError(e instanceof Error ? e.message : "查询失败");
    }
  }, [accessToken, filterCameraId, filterEventTypes, filterStart, filterEnd, page]);

  const handleCreateRule = async () => {
    setError(null);
    try {
      const geometry = advancedMode && ruleGeometryJson
        ? JSON.parse(ruleGeometryJson)
        : { points: editorPoints };
      const payload: RegionRuleCreate = {
        camera_id: Number(ruleCameraId),
        name: ruleName,
        rule_type: ruleType,
        geometry,
        config: ruleConfig ? JSON.parse(ruleConfig) : null,
      };
      await createRegionRule(payload, { accessToken });
      setShowRuleForm(false);
      setRuleName("");
      setEditorPoints([[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]);
      setRuleConfig('{}');
      setRuleGeometryJson('');
      await loadRules();
    } catch (e) {
      setError(e instanceof Error ? e.message : "创建规则失败");
    }
  };

  const handleToggleRule = async (rule: RegionRule) => {
    try {
      await updateRegionRule(
        rule.id,
        { status: rule.status === "active" ? "disabled" : "active" },
        { accessToken },
      );
      await loadRules();
    } catch (e) {
      setError(e instanceof Error ? e.message : "更新规则失败");
    }
  };

  const handleDeleteRule = async (ruleId: number) => {
    try {
      await deleteRegionRule(ruleId, { accessToken });
      await loadRules();
    } catch (e) {
      setError(e instanceof Error ? e.message : "删除规则失败");
    }
  };

  const toggleEventType = (t: string) => {
    setFilterEventTypes((prev) =>
      prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t],
    );
  };

  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  return (
    <section className="page events-page">
      <h2 className="events-page__title">事件查询</h2>
      {error && <p className="events-error">{error}</p>}

      {/* Rules Panel */}
      <div className="events-rules-panel">
        <div className="events-rules-header">
          <h3>
            事件规则
            <button
              type="button"
              className="events-toggle-btn"
              onClick={() => setShowRules(!showRules)}
            >
              {showRules ? "收起" : "展开"}
            </button>
          </h3>
          {showRules && (
            <button
              type="button"
              className="events-add-btn"
              onClick={() => setShowRuleForm(!showRuleForm)}
            >
              {showRuleForm ? "取消" : "添加规则"}
            </button>
          )}
        </div>

        {showRules && showRuleForm && (
          <div className="events-rule-form">
            <div className="events-rule-form__row">
              <label>
                摄像头
                <select
                  value={ruleCameraId}
                  onChange={(e) => setRuleCameraId(e.target.value)}
                >
                  <option value="">选择摄像头</option>
                  {cameras.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                名称
                <input
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  placeholder="规则名称"
                />
              </label>
              <label>
                类型
                <select
                  value={ruleType}
                  onChange={(e) => setRuleType(e.target.value as "region" | "line")}
                >
                  <option value="region">区域</option>
                  <option value="line">线</option>
                </select>
              </label>
            </div>
            {selectedCameraSlug && !advancedMode ? (
              <RegionEditorOverlay
                cameraSlug={selectedCameraSlug}
                ruleType={ruleType}
                points={editorPoints}
                onChange={setEditorPoints}
              />
            ) : null}

            {advancedMode ? (
              <div className="events-rule-form__row">
                <label>
                  几何 (JSON)
                  <textarea
                    value={ruleGeometryJson}
                    onChange={(e) => setRuleGeometryJson(e.target.value)}
                    rows={3}
                    placeholder='{"points": [[0.2,0.2],[0.8,0.2],[0.8,0.8],[0.2,0.8]]}'
                  />
                </label>
              </div>
            ) : null}

            <div className="events-rule-form__row">
              <label>
                配置 (JSON, 可选)
                <textarea
                  value={ruleConfig}
                  onChange={(e) => setRuleConfig(e.target.value)}
                  rows={2}
                  placeholder='{"dwell_threshold_seconds": 30}'
                />
              </label>
              <label className="events-rule-form__toggle">
                <input
                  type="checkbox"
                  checked={advancedMode}
                  onChange={(e) => setAdvancedMode(e.target.checked)}
                />
                高级模式 (手动 JSON)
              </label>
            </div>
            <button
              type="button"
              className="events-submit-btn"
              onClick={handleCreateRule}
              disabled={!ruleCameraId || !ruleName}
            >
              创建
            </button>
          </div>
        )}

        {showRules && rules.filter((r) => !r.config?.auto_generated).length > 0 && (
          <table className="events-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>名称</th>
                <th>摄像头</th>
                <th>类型</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {rules.filter((r) => !r.config?.auto_generated).map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>{r.name}</td>
                  <td>{cameras.find((c) => c.id === r.camera_id)?.name ?? r.camera_id}</td>
                  <td>{r.rule_type === "region" ? "区域" : "线"}</td>
                  <td>
                    <span className={`events-status events-status--${r.status}`}>
                      {r.status === "active" ? "启用" : "禁用"}
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="events-action-btn"
                      onClick={() => handleToggleRule(r)}
                    >
                      {r.status === "active" ? "禁用" : "启用"}
                    </button>
                    <button
                      type="button"
                      className="events-action-btn events-action-btn--danger"
                      onClick={() => handleDeleteRule(r.id)}
                    >
                      删除
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {showRules && rules.length === 0 && (
          <p className="events-empty">暂无规则，请点击"添加规则"创建。</p>
        )}
      </div>

      {/* Event Query Panel */}
      <div className="events-query-panel">
        <h3>事件列表</h3>
        <div className="events-filter-bar">
          <label>
            摄像头
            <select
              value={filterCameraId}
              onChange={(e) => setFilterCameraId(e.target.value)}
            >
              <option value="">全部</option>
              {cameras.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <div className="events-filter-bar__types">
            {ALL_EVENT_TYPES.map((t) => (
              <label key={t} className="events-checkbox">
                <input
                  type="checkbox"
                  checked={filterEventTypes.includes(t)}
                  onChange={() => toggleEventType(t)}
                />
                {EVENT_TYPE_LABELS[t]}
              </label>
            ))}
          </div>
          <label>
            开始
            <input
              type="datetime-local"
              value={filterStart}
              onChange={(e) => setFilterStart(e.target.value)}
            />
          </label>
          <label>
            结束
            <input
              type="datetime-local"
              value={filterEnd}
              onChange={(e) => setFilterEnd(e.target.value)}
            />
          </label>
          <button type="button" className="events-submit-btn" onClick={() => { setPage(0); handleQuery(); }}>
            查询
          </button>
        </div>

        {events.length > 0 ? (
          <>
            <table className="events-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>摄像头</th>
                  <th>规则</th>
                  <th>事件类型</th>
                  <th>轨迹ID</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {events.map((ev) => (
                  <tr key={ev.id}>
                    <td>{new Date(ev.occurred_at).toLocaleString("zh-CN")}</td>
                    <td>{cameras.find((c) => c.id === ev.camera_id)?.name ?? ev.camera_id}</td>
                    <td>{ev.rule_name ?? ev.rule_id}</td>
                    <td>{EVENT_TYPE_LABELS[ev.event_type] ?? ev.event_type}</td>
                    <td>{ev.track_id}</td>
                    <td className="events-detail-cell">
                      {ev.detail ? JSON.stringify(ev.detail) : "-"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="events-pagination">
              <button
                type="button"
                disabled={page === 0}
                onClick={() => { setPage(page - 1); handleQuery(); }}
              >
                上一页
              </button>
              <span>
                第 {page + 1} / {totalPages} 页 (共 {totalCount} 条)
              </span>
              <button
                type="button"
                disabled={page + 1 >= totalPages}
                onClick={() => { setPage(page + 1); handleQuery(); }}
              >
                下一页
              </button>
            </div>
          </>
        ) : (
          <p className="events-empty">暂无事件数据，请设置查询条件后点击"查询"。</p>
        )}
      </div>
    </section>
  );
}
