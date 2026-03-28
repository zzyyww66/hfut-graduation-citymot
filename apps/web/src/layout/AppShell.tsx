import { NavLink, Outlet, useLocation } from "react-router-dom";

export type ShellSection = {
  path: string;
  label: string;
  navPhase: string;
  description: string;
  phaseTag: string;
  futurePhases: string[];
};

export const SHELL_SECTIONS: ShellSection[] = [
  {
    path: "/",
    label: "Overview",
    navPhase: "Foundation",
    description:
      "Phase 1 establishes the platform shell, API boundary, and navigation structure.",
    phaseTag: "Phase 1",
    futurePhases: [
      "Online device count",
      "Active streams",
      "Storage and service health summaries",
    ],
  },
  {
    path: "/realtime",
    label: "Realtime Monitoring",
    navPhase: "Phase 6",
    description:
      "Reserved for multi-camera live monitoring with a user-selected main analysis channel.",
    phaseTag: "Reserved for Phase 6",
    futurePhases: [
      "Multi-camera live view",
      "Main analysis channel selection",
      "Realtime overlays and device health",
    ],
  },
  {
    path: "/history",
    label: "Historical Analysis",
    navPhase: "Phases 7-8",
    description:
      "Reserved for replay, track search, and result-version-aware analysis.",
    phaseTag: "Reserved for Phases 7 and 8",
    futurePhases: [
      "Single-camera playback",
      "Synchronized multi-camera playback",
      "Track search and version selection",
    ],
  },
  {
    path: "/algorithm-lab",
    label: "Algorithm Lab",
    navPhase: "Phase 10",
    description:
      "Reserved for frame-accurate tracker explanation and baseline-vs-improved comparison.",
    phaseTag: "Reserved for Phase 10",
    futurePhases: [
      "Evolution mode",
      "Decision explanations",
      "Baseline-vs-improved comparison",
    ],
  },
  {
    path: "/devices",
    label: "Device & Rule Management",
    navPhase: "Phases 3 and 9",
    description:
      "Reserved for cameras, edge nodes, stream configuration, and rule lifecycle management.",
    phaseTag: "Reserved for Phases 3 and 9",
    futurePhases: [
      "Cameras and edge nodes",
      "Stream configuration",
      "Region rules and retention settings",
    ],
  },
  {
    path: "/system",
    label: "System Management",
    navPhase: "Phase 2+",
    description:
      "Reserved for users, permissions, audit logs, analysis jobs, and platform settings.",
    phaseTag: "Reserved for Phase 2 and later",
    futurePhases: [
      "Users, roles, and permissions",
      "Audit logs",
      "Analysis jobs and system settings",
    ],
  },
];

export function AppShell() {
  const location = useLocation();
  const activeItem =
    SHELL_SECTIONS.find((item) =>
      item.path === "/"
        ? location.pathname === "/"
        : location.pathname.startsWith(item.path),
    ) ?? SHELL_SECTIONS[0];

  return (
    <div className="shell">
      <aside className="sidebar" aria-label="Primary navigation">
        <div className="sidebar__inner">
          <div className="brand-block">
            <p className="brand-block__eyebrow">City operations console</p>
            <div className="brand">City MOT Platform</div>
            <p className="brand-block__copy">
              Phase 1 installs the navigation frame future platform phases will
              fill rather than redesign.
            </p>
          </div>

          <nav className="nav">
            {SHELL_SECTIONS.map((item) => (
              <NavLink
                key={item.path}
                to={item.path}
                end={item.path === "/"}
                className={({ isActive }) =>
                  isActive ? "nav-link nav-link--active" : "nav-link"
                }
              >
                <span className="nav-link__label">{item.label}</span>
                <span className="nav-link__phase">{item.navPhase}</span>
              </NavLink>
            ))}
          </nav>
        </div>
      </aside>

      <main className="workspace">
        <header className="workspace__header">
          <div>
            <p className="workspace__eyebrow">Current workspace</p>
            <h1 className="workspace__title">{activeItem.label}</h1>
          </div>
          <div className="workspace__status">
            <span className="status-dot" aria-hidden="true" />
            Phase 1 placeholder shell
          </div>
        </header>

        <div className="workspace__body">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
