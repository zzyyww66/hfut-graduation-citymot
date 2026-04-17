import { NavLink, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "../auth/AuthProvider";
import type { AppSectionKey } from "../auth/types";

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

export const SHELL_SECTIONS: ShellSection[] = [
  {
    key: "overview",
    path: "/",
    label: "总览",
    navPhase: "",
    description: "系统总览，包含健康状态、设备摘要与快捷导航。",
    phaseTag: "总览",
    futurePhases: [],
  },
  {
    key: "realtime",
    path: "/realtime",
    label: "实时监控",
    navPhase: "",
    description: "多摄像头实时监控，支持检测框叠加与操作员聚焦控制。",
    phaseTag: "实时监控",
    futurePhases: [],
  },
  {
    key: "history",
    path: "/history",
    label: "历史分析",
    navPhase: "",
    description: "历史分析工作区，支持离线重分析、结果版本管理、轨迹搜索与回放。",
    phaseTag: "历史分析",
    futurePhases: [],
  },
  {
    key: "events",
    path: "/events",
    label: "事件查询",
    navPhase: "",
    description: "事件规则管理与事件查询。",
    phaseTag: "事件查询",
    futurePhases: [],
  },
  {
    key: "statistics",
    path: "/statistics",
    label: "统计分析",
    navPhase: "",
    description: "交通统计与趋势分析。",
    phaseTag: "统计分析",
    futurePhases: [],
  },
  {
    key: "devices",
    path: "/devices",
    label: "设备管理",
    navPhase: "",
    description: "摄像头注册、边缘节点管理、流会话与录制健康状态。",
    phaseTag: "设备管理",
    futurePhases: [],
  },
  {
    key: "system",
    path: "/system",
    label: "系统管理",
    navPhase: "",
    description: "用户、角色、权限与审计日志。",
    phaseTag: "系统管理",
    futurePhases: [],
  },
];

export function getVisibleShellSections(sectionKeys: AppSectionKey[]): ShellSection[] {
  const allowedKeys = new Set(sectionKeys);

  return SHELL_SECTIONS.filter((section) => allowedKeys.has(section.key));
}

export function getDefaultShellPath(sectionKeys: AppSectionKey[]): string {
  const visibleSections = getVisibleShellSections(sectionKeys);
  const functionalSections = visibleSections.filter(
    (section) => !section.placeholderOnly,
  );

  return functionalSections[0]?.path ?? visibleSections[0]?.path ?? "/";
}

export function AppShell() {
  const location = useLocation();
  const { logout, session } = useAuth();

  if (session === null) {
    return null;
  }

  const visibleSections = getVisibleShellSections(session.sections);

  if (visibleSections.length === 0) {
    return (
      <div className="shell">
        <main className="workspace">
          <section className="page">
            <div>
              <p className="page__eyebrow">需要权限</p>
              <h1 className="page__title">未分配任何功能模块</h1>
            </div>
            <p className="page__description">
              账户验证成功，但当前未分配任何前端功能模块。
            </p>
            <button className="session-button" onClick={logout} type="button">
              退出登录
            </button>
          </section>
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
    <div className="shell">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="sidebar__inner">
          <div className="brand-block">
            <div className="brand">城市MOT</div>
          </div>

          <nav className="nav">
            {visibleSections.map((item) => (
              <NavLink
                key={item.path}
                to={item.path}
                end={item.path === "/"}
                className={({ isActive }) =>
                  isActive ? "nav-link nav-link--active" : "nav-link"
                }
              >
                <span className="nav-link__label">{item.label}</span>
              </NavLink>
            ))}
          </nav>

          <div className="sidebar__session">
            <div className="sidebar__session-name">{session.user.display_name}</div>
            <p className="sidebar__session-copy">{session.user.email}</p>
            <button className="session-button" onClick={logout} type="button">
              退出登录
            </button>
          </div>
        </div>
      </aside>

      <main className="workspace">
        <div className="workspace__body">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
