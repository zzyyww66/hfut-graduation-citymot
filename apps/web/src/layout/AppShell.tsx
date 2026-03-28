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
      "Shared command center orientation",
      "System-wide health snapshot",
      "Landing workflow for operators",
    ],
  },
  {
    path: "/realtime",
    label: "Realtime Monitoring",
    navPhase: "Phase 6",
    description:
      "Reserved for live camera operations, alert context, and active event coordination.",
    phaseTag: "Reserved for Phase 6",
    futurePhases: [
      "Live stream wall and focus view",
      "Realtime incident panels",
      "Operator escalation controls",
    ],
  },
  {
    path: "/history",
    label: "Historical Analysis",
    navPhase: "Phases 7-8",
    description:
      "Reserved for timeline review, retrieval workflows, and offline evidence handling.",
    phaseTag: "Reserved for Phases 7 and 8",
    futurePhases: [
      "Playback and scrubbing workspace",
      "Track search and filtering",
      "Export-oriented review tooling",
    ],
  },
  {
    path: "/algorithm-lab",
    label: "Algorithm Lab",
    navPhase: "Phase 10",
    description:
      "Reserved for experiment-facing algorithm evaluation once the platform data loop exists.",
    phaseTag: "Reserved for Phase 10",
    futurePhases: [
      "Model and tracker comparisons",
      "Run summaries and diagnostics",
      "Research-facing validation surfaces",
    ],
  },
  {
    path: "/devices",
    label: "Device & Rule Management",
    navPhase: "Phases 3 and 9",
    description:
      "Reserved for edge inventory, stream configuration, and rule lifecycle management.",
    phaseTag: "Reserved for Phases 3 and 9",
    futurePhases: [
      "Device registry and status",
      "Zone and rule configuration",
      "Deployment-oriented configuration review",
    ],
  },
  {
    path: "/system",
    label: "System Management",
    navPhase: "Phase 2+",
    description:
      "Reserved for platform settings, operational controls, and later administration tasks.",
    phaseTag: "Reserved for Phase 2 and later",
    futurePhases: [
      "Platform configuration surfaces",
      "Background job and service status",
      "Administrative controls and auditing",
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
