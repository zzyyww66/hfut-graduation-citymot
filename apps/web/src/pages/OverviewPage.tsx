import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../lib/api";
import { listCameras, listEdgeNodes, listStreamSessions } from "../devices/deviceApi";
import type { Camera, EdgeNode, StreamSession } from "../devices/types";

type OverviewPageProps = {
  accessToken: string;
};

type HealthStatus = { status: string; app_name: string };

export function OverviewPage({ accessToken }: OverviewPageProps) {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [nodes, setNodes] = useState<EdgeNode[]>([]);
  const [sessions, setSessions] = useState<StreamSession[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [h, c, n, s] = await Promise.all([
          apiRequest<HealthStatus>("/healthz", { accessToken }),
          listCameras({ accessToken }),
          listEdgeNodes({ accessToken }),
          listStreamSessions({ accessToken }),
        ]);
        if (!cancelled) {
          setHealth(h);
          setCameras(c);
          setNodes(n);
          setSessions(s);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "加载失败");
      }
    }
    load();
    return () => { cancelled = true; };
  }, [accessToken]);

  const activeSessions = sessions.filter((s) => s.status === "running" || s.status === "starting");

  return (
    <section className="page overview-page">
      <div className="overview-header">
        <h2 className="overview-header__title">系统总览</h2>
        <span className={`overview-health ${health?.status === "ok" ? "overview-health--ok" : ""}`}>
          {health?.status === "ok" ? "系统正常" : "加载中..."}
        </span>
      </div>

      {error && <p className="overview-error">{error}</p>}

      <div className="overview-cards">
        <div className="overview-card">
          <span className="overview-card__value">{cameras.length}</span>
          <span className="overview-card__label">摄像头</span>
        </div>
        <div className="overview-card">
          <span className="overview-card__value">{nodes.length}</span>
          <span className="overview-card__label">边缘节点</span>
        </div>
        <div className="overview-card">
          <span className="overview-card__value">{activeSessions.length}</span>
          <span className="overview-card__label">活跃流</span>
        </div>
        <div className="overview-card">
          <span className="overview-card__value">{sessions.length}</span>
          <span className="overview-card__label">总会话数</span>
        </div>
      </div>

      <div className="overview-nav">
        <Link to="/realtime" className="overview-nav__link">
          <span className="overview-nav__icon">&#9654;</span>
          <div>
            <span className="overview-nav__link-title">实时监控</span>
            <span className="overview-nav__link-desc">实时摄像头画面与检测框叠加</span>
          </div>
        </Link>
        <Link to="/history" className="overview-nav__link">
          <span className="overview-nav__icon">&#128337;</span>
          <div>
            <span className="overview-nav__link-title">历史分析</span>
            <span className="overview-nav__link-desc">回放、重分析与轨迹搜索</span>
          </div>
        </Link>
        <Link to="/events" className="overview-nav__link">
          <span className="overview-nav__icon">&#9888;</span>
          <div>
            <span className="overview-nav__link-title">事件查询</span>
            <span className="overview-nav__link-desc">事件规则管理与事件查询</span>
          </div>
        </Link>
        <Link to="/statistics" className="overview-nav__link">
          <span className="overview-nav__icon">&#128200;</span>
          <div>
            <span className="overview-nav__link-title">统计分析</span>
            <span className="overview-nav__link-desc">交通统计与趋势分析</span>
          </div>
        </Link>
        <Link to="/devices" className="overview-nav__link">
          <span className="overview-nav__icon">&#128247;</span>
          <div>
            <span className="overview-nav__link-title">设备管理</span>
            <span className="overview-nav__link-desc">摄像头注册与流管理</span>
          </div>
        </Link>
        <Link to="/system" className="overview-nav__link">
          <span className="overview-nav__icon">&#9881;</span>
          <div>
            <span className="overview-nav__link-title">系统管理</span>
            <span className="overview-nav__link-desc">用户、角色与审计日志</span>
          </div>
        </Link>
      </div>

      <div className="overview-cameras">
        <h3 className="overview-cameras__title">已注册摄像头</h3>
        <div className="overview-cameras__grid">
          {cameras.map((cam) => (
            <div key={cam.id} className="overview-camera-chip">
              <span className="overview-camera-chip__name">{cam.name}</span>
              <span className="overview-camera-chip__type">{cam.source_type}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
