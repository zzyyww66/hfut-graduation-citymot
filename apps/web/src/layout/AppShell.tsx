import { useEffect, useMemo, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  BarChart3,
  ChevronsLeft,
  ChevronsRight,
  History as HistoryIcon,
  LayoutDashboard,
  LogOut,
  MonitorPlay,
  Shield,
  Siren,
  Video,
} from "lucide-react";

import { useAuth } from "../auth/AuthProvider";
import type { AppSectionKey } from "../auth/types";
import { IconButton, StatusDot, Tooltip } from "../ui";

import "./shell.css";

export type ShellSection = {
  key: AppSectionKey;
  path: string;
  label: string;
  navPhase: string;
  description: string;
  phaseTag: string;
  futurePhases: string[];
  placeholderOnly?: boolean;
};

type NavMeta = {
  icon: typeof LayoutDashboard;
  label: string;
  description: string;
};

const NAV_META: Record<AppSectionKey, NavMeta> = {
  overview: { icon: LayoutDashboard, label: "总览", description: "系统健康、设备摘要、快速导航" },
  realtime: { icon: MonitorPlay, label: "实时监控", description: "多摄像头实时画面与检测叠加" },
  history: { icon: HistoryIcon, label: "历史分析", description: "回放、重分析、轨迹搜索" },
  events: { icon: Siren, label: "事件查询", description: "事件规则与事件检索" },
  statistics: { icon: BarChart3, label: "统计分析", description: "交通趋势与空间分布" },
  devices: { icon: Video, label: "设备管理", description: "摄像头、边缘节点、录制" },
  system: { icon: Shield, label: "系统管理", description: "用户、角色、权限、审计" },
};

export const SHELL_SECTIONS: ShellSection[] = (Object.keys(NAV_META) as AppSectionKey[]).map(
  (key) => {
    const meta = NAV_META[key];
    const path = key === "overview" ? "/" : `/${key}`;
    return {
      key,
      path,
      label: meta.label,
      navPhase: "",
      description: meta.description,
      phaseTag: meta.label,
      futurePhases: [],
    };
  },
);

export function getVisibleShellSections(sectionKeys: AppSectionKey[]): ShellSection[] {
  const allowedKeys = new Set(sectionKeys);
  return SHELL_SECTIONS.filter((section) => allowedKeys.has(section.key));
}

export function getDefaultShellPath(sectionKeys: AppSectionKey[]): string {
  const visibleSections = getVisibleShellSections(sectionKeys);
  const functionalSections = visibleSections.filter((section) => !section.placeholderOnly);
  return functionalSections[0]?.path ?? visibleSections[0]?.path ?? "/";
}

function initials(name: string): string {
  if (!name) return "?";
  const chars = name.trim().split(/\s+/);
  if (chars.length === 1) {
    return chars[0].slice(0, 2);
  }
  return `${chars[0][0] ?? ""}${chars[chars.length - 1][0] ?? ""}`.toUpperCase();
}

function useClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const handle = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(handle);
  }, []);
  return now;
}

function formatClock(now: Date): string {
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}

export function AppShell() {
  const location = useLocation();
  const { logout, session } = useAuth();
  const [collapsed, setCollapsed] = useState(false);
  const clock = useClock();

  const visibleSections = useMemo(
    () => (session ? getVisibleShellSections(session.sections) : []),
    [session],
  );

  if (session === null) return null;

  if (visibleSections.length === 0) {
    return (
      <div className="ds-shell">
        <main className="ds-workspace">
          <div className="ds-workspace__body">
            <div
              style={{
                display: "grid",
                gap: "var(--sp-3)",
                padding: "var(--sp-10)",
                background: "var(--c-bg-elev-1)",
                border: "1px solid var(--c-border)",
                borderRadius: "var(--rd-lg)",
                textAlign: "center",
              }}
            >
              <h1 style={{ fontSize: "var(--fs-lg)" }}>未分配任何功能模块</h1>
              <p style={{ color: "var(--c-text-3)" }}>
                账户验证成功，但当前未分配任何前端功能模块。
              </p>
              <IconButton
                icon={<LogOut size={16} />}
                label="退出登录"
                onClick={logout}
              />
            </div>
          </div>
        </main>
      </div>
    );
  }

  const activeItem =
    visibleSections.find((item) =>
      item.path === "/"
        ? location.pathname === "/"
        : location.pathname.startsWith(item.path),
    ) ?? visibleSections[0];

  return (
    <div className={`ds-shell ${collapsed ? "ds-shell--collapsed" : ""}`}>
      <aside
        className={`ds-sidebar ${collapsed ? "ds-sidebar--collapsed" : ""}`}
        aria-label="Primary navigation"
      >
        <div className="ds-sidebar__brand">
          <div className="ds-sidebar__brand-mark" aria-hidden>
            <span
              style={{
                fontFamily: "var(--font-mono)",
                fontSize: 11,
                fontWeight: 600,
                letterSpacing: "-0.03em",
              }}
            >
              MOT
            </span>
          </div>
          <span className="ds-sidebar__brand-name">城市 MOT</span>
        </div>

        <nav className="ds-sidenav">
          {visibleSections.map((item) => {
            const meta = NAV_META[item.key];
            const Icon = meta.icon;
            return (
              <Tooltip key={item.path} label={collapsed ? meta.label : meta.description}>
                <NavLink
                  to={item.path}
                  end={item.path === "/"}
                  className={({ isActive }) =>
                    isActive ? "ds-sidenav__link ds-sidenav__link--active" : "ds-sidenav__link"
                  }
                >
                  <span className="ds-sidenav__icon">
                    <Icon size={18} strokeWidth={1.8} />
                  </span>
                  <span className="ds-sidenav__label">{meta.label}</span>
                </NavLink>
              </Tooltip>
            );
          })}
        </nav>

        <div className="ds-sidebar__foot">
          <div className="ds-avatar" aria-hidden>
            {initials(session.user.display_name || session.user.email)}
          </div>
          <div className="ds-sidebar__foot-meta">
            <span className="ds-sidebar__foot-name">{session.user.display_name}</span>
            <span className="ds-sidebar__foot-email">{session.user.email}</span>
          </div>
          <IconButton
            icon={<LogOut size={16} />}
            label="退出登录"
            onClick={logout}
            data-action="logout"
          />
        </div>
      </aside>

      <main className="ds-workspace">
        <div className="ds-topbar">
          <IconButton
            icon={collapsed ? <ChevronsRight size={16} /> : <ChevronsLeft size={16} />}
            label={collapsed ? "展开侧栏" : "收起侧栏"}
            onClick={() => setCollapsed((v) => !v)}
          />
          <span
            style={{
              fontSize: "var(--fs-sm)",
              fontWeight: "var(--fw-semibold)",
              color: "var(--c-text-1)",
            }}
          >
            {activeItem ? activeItem.label : ""}
          </span>

          <div className="ds-topbar__spacer" />

          <Tooltip label="系统服务在线">
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                fontSize: "var(--fs-xs)",
                color: "var(--c-text-3)",
              }}
            >
              <StatusDot tone="success" size="sm" />
              <span>在线</span>
            </span>
          </Tooltip>

          <div className="ds-topbar__clock" aria-label="当前时间">
            {formatClock(clock)}
          </div>
        </div>

        <div className="ds-workspace__body">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
