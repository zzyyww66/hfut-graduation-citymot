import { Navigate, Route, Routes, useLocation } from "react-router-dom";

import { useAuth } from "./auth/AuthProvider";
import {
  AppShell,
  getDefaultShellPath,
  getVisibleShellSections,
  type ShellSection,
} from "./layout/AppShell";
import { DevicesPage } from "./pages/DevicesPage";
import { HistoryPage } from "./pages/HistoryPage";
import { LoginPage } from "./pages/LoginPage";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { RealtimePage } from "./pages/RealtimePage";

function renderPlaceholderPage(section: ShellSection) {
  return (
    <PlaceholderPage
      title={section.label}
      description={section.description}
      phaseTag={section.phaseTag}
      routePath={section.path}
      futurePhases={section.futurePhases}
    />
  );
}

function renderSection(section: ShellSection, accessToken: string, canManageDevices: boolean) {
  if (section.key === "devices") {
    return <DevicesPage accessToken={accessToken} canManageDevices={canManageDevices} />;
  }

  if (section.key === "realtime") {
    return <RealtimePage accessToken={accessToken} />;
  }

  if (section.key === "history") {
    return <HistoryPage accessToken={accessToken} />;
  }

  return renderPlaceholderPage(section);
}

function ProtectedShell() {
  const location = useLocation();
  const { status, session } = useAuth();

  if (status === "loading") {
    return (
      <main className="auth-page auth-page--loading">
        <section className="auth-card auth-card--compact">
          <p className="auth-card__eyebrow">Restoring session</p>
          <h1 className="auth-card__title">Checking shell access</h1>
          <p className="auth-card__copy">
            Reconnecting to the role-aware workspace without changing the Phase 1
            shell.
          </p>
        </section>
      </main>
    );
  }

  if (status === "unauthenticated" || session === null) {
    return <Navigate replace state={{ from: location }} to="/login" />;
  }

  return <AppShell />;
}

export function AppRoutes() {
  const { session } = useAuth();
  const visibleSections =
    session === null ? [] : getVisibleShellSections(session.sections);
  const hasVisibleSections = visibleSections.length > 0;
  const defaultPath = getDefaultShellPath(session?.sections ?? []);
  const accessToken = session?.access_token ?? "";
  const canManageDevices = session?.permissions.includes("devices:manage") ?? false;

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      <Route element={<ProtectedShell />}>
        {!hasVisibleSections ? <Route index element={null} /> : null}
        {visibleSections.map((section) =>
          section.path === "/" ? (
            <Route
              key={section.path}
              index
              element={renderSection(section, accessToken, canManageDevices)}
            />
          ) : (
            <Route
              key={section.path}
              path={section.path}
              element={renderSection(section, accessToken, canManageDevices)}
            />
          ),
        )}
        <Route
          path="*"
          element={hasVisibleSections ? <Navigate replace to={defaultPath} /> : null}
        />
      </Route>
    </Routes>
  );
}
