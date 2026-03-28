import { NavLink, Outlet, useLocation } from "react-router-dom";

const NAV_ITEMS = [
  {
    to: "/",
    label: "Overview",
    phase: "Foundation",
  },
  {
    to: "/realtime",
    label: "Realtime Monitoring",
    phase: "Phase 6",
  },
  {
    to: "/history",
    label: "Historical Analysis",
    phase: "Phases 7-8",
  },
  {
    to: "/algorithm-lab",
    label: "Algorithm Lab",
    phase: "Phase 10",
  },
  {
    to: "/devices",
    label: "Device & Rule Management",
    phase: "Phases 3 and 9",
  },
  {
    to: "/system",
    label: "System Management",
    phase: "Phase 2+",
  },
] as const;

export function AppShell() {
  const location = useLocation();
  const activeItem =
    NAV_ITEMS.find((item) =>
      item.to === "/"
        ? location.pathname === "/"
        : location.pathname.startsWith(item.to),
    ) ?? NAV_ITEMS[0];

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
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                className={({ isActive }) =>
                  isActive ? "nav-link nav-link--active" : "nav-link"
                }
              >
                <span className="nav-link__label">{item.label}</span>
                <span className="nav-link__phase">{item.phase}</span>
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
