import { Navigate, Route, Routes, useLocation } from "react-router-dom";

import { useAuth } from "./auth/AuthProvider";
import {
  AppShell,
  getDefaultShellPath,
  getVisibleShellSections,
  type ShellSection,
} from "./layout/AppShell";
import { DevicesPage } from "./pages/DevicesPage";
import { EventsPage } from "./pages/EventsPage";
import { HistoryAnalysisJobDetailPage } from "./pages/HistoryAnalysisJobDetailPage";
import { HistoryPage } from "./pages/HistoryPage";
import { HistoryTrackDetailPage } from "./pages/HistoryTrackDetailPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { RealtimePage } from "./pages/RealtimePage";
import { StatisticsPage } from "./pages/StatisticsPage";
import { SystemPage } from "./pages/SystemPage";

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
  if (section.key === "overview") {
    return <OverviewPage accessToken={accessToken} />;
  }

  if (section.key === "devices") {
    return <DevicesPage accessToken={accessToken} canManageDevices={canManageDevices} />;
  }

  if (section.key === "realtime") {
    return <RealtimePage accessToken={accessToken} />;
  }

  if (section.key === "history") {
    return <HistoryPage accessToken={accessToken} />;
  }

  if (section.key === "events") {
    return <EventsPage accessToken={accessToken} />;
  }

  if (section.key === "statistics") {
    return <StatisticsPage accessToken={accessToken} />;
  }

  if (section.key === "system") {
    return <SystemPage accessToken={accessToken} />;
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
  const hasHistorySection = visibleSections.some((section) => section.key === "history");
  const defaultPath = getDefaultShellPath(session?.sections ?? []);
  const defaultSection =
    visibleSections.find((section) => section.path === defaultPath) ??
    visibleSections[0] ??
    null;
  const accessToken = session?.access_token ?? "";
  const canManageDevices = session?.permissions.includes("devices:manage") ?? false;

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      <Route element={<ProtectedShell />}>
        {!hasVisibleSections ? <Route index element={null} /> : null}
        {hasVisibleSections ? (
          <Route
            index
            element={
              defaultPath === "/" && defaultSection !== null ? (
                renderSection(defaultSection, accessToken, canManageDevices)
              ) : (
                <Navigate replace to={defaultPath} />
              )
            }
          />
        ) : null}
        {hasHistorySection ? (
          <Route
            path="/history/jobs/:jobId"
            element={<HistoryAnalysisJobDetailPage accessToken={accessToken} />}
          />
        ) : null}
        {hasHistorySection ? (
          <Route
            path="/history/tracks/:trackKey"
            element={<HistoryTrackDetailPage accessToken={accessToken} />}
          />
        ) : null}
        {visibleSections.map((section) =>
          section.path === "/" ? null : (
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
