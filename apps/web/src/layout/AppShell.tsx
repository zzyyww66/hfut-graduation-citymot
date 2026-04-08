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
    label: "Overview",
    navPhase: "Foundation",
    description:
      "Phase 1 establishes the platform shell, API boundary, and navigation structure.",
    phaseTag: "Phase 1",
    placeholderOnly: true,
    futurePhases: [
      "Online device count",
      "Active streams",
      "Storage and service health summaries",
    ],
  },
  {
    key: "realtime",
    path: "/realtime",
    label: "Realtime Control Tower",
    navPhase: "Phase 6",
    description:
      "Phase 6 control tower with one dominant analysis channel, live secondaries, and operator-led focus controls.",
    phaseTag: "Phase 6 dashboard",
    futurePhases: [
      "Reconnect and stale-state operator UX",
      "Event-to-focus handoff and history transfer workflows",
      "Responsive drawer treatment for dense incident review",
    ],
  },
  {
    key: "history",
    path: "/history",
    label: "Historical Analysis",
    navPhase: "Phase 8",
    description:
      "Phase 8 history analysis workspace with offline re-analysis, result-version switching, track search, and replay handoff.",
    phaseTag: "Phase 8 history analysis workspace",
    futurePhases: ["Event-query handoff in Phase 9"],
  },
  {
    key: "algorithm-lab",
    path: "/algorithm-lab",
    label: "Algorithm Lab",
    navPhase: "Phase 10",
    description:
      "Reserved for frame-accurate tracker explanation and baseline-vs-improved comparison.",
    phaseTag: "Reserved for Phase 10",
    placeholderOnly: true,
    futurePhases: [
      "Evolution mode",
      "Decision explanations",
      "Baseline-vs-improved comparison",
    ],
  },
  {
    key: "devices",
    path: "/devices",
    label: "Device Management",
    navPhase: "Phase 3",
    description:
      "Phase 3 device operations with camera registry, source setup, and stream-session controls.",
    phaseTag: "Phase 3",
    futurePhases: [
      "Recording indicators from Phase 4",
      "Edge result ingest from Phase 5",
      "Rule lifecycle management in Phase 9",
    ],
  },
  {
    key: "system",
    path: "/system",
    label: "System Management",
    navPhase: "Phase 2+",
    description:
      "Reserved for users, permissions, audit logs, analysis jobs, and platform settings.",
    phaseTag: "Reserved for Phase 2 and later",
    placeholderOnly: true,
    futurePhases: [
      "Users, roles, and permissions",
      "Audit logs",
      "Analysis jobs and system settings",
    ],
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
              <p className="page__eyebrow">Access required</p>
              <h1 className="page__title">No shell sections assigned</h1>
            </div>
            <p className="page__description">
              This account authenticated successfully, but it does not currently
              map to any frontend section.
            </p>
            <button className="session-button" onClick={logout} type="button">
              Log out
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
            <p className="brand-block__eyebrow">City operations console</p>
            <div className="brand">City MOT Platform</div>
            <p className="brand-block__copy">
              The Phase 1 shell stays intact while Phase 2 starts enforcing
              backend-driven section access.
            </p>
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
                <span className="nav-link__phase">{item.navPhase}</span>
              </NavLink>
            ))}
          </nav>

          <div className="sidebar__session">
            <p className="sidebar__session-eyebrow">Signed in as</p>
            <div className="sidebar__session-name">{session.user.display_name}</div>
            <p className="sidebar__session-copy">{session.user.email}</p>
            <p className="sidebar__session-copy">
              Roles: {session.user.roles.join(", ")}
            </p>
            <button className="session-button" onClick={logout} type="button">
              Log out
            </button>
          </div>
        </div>
      </aside>

      <main className="workspace">
        <header className="workspace__header">
          <div>
            <p className="workspace__eyebrow">Current workspace</p>
            <h1 className="workspace__title">{activeItem.label}</h1>
          </div>

          <div className="workspace__header-actions">
            <div className="workspace__identity">
              <span className="workspace__identity-name">
                {session.user.display_name}
              </span>
              <span className="workspace__identity-meta">
                {session.user.roles.join(" · ")}
              </span>
            </div>
            <div className="workspace__status">
              <span className="status-dot" aria-hidden="true" />
              Role-aware shell
            </div>
          </div>
        </header>

        <div className="workspace__body">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
