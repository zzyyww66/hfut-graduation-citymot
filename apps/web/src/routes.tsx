import { Route, Routes } from "react-router-dom";

import { AppShell } from "./layout/AppShell";
import { PlaceholderPage } from "./pages/PlaceholderPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route
          index
          element={
            <PlaceholderPage
              title="Overview"
              description="Phase 1 establishes the platform shell, API boundary, and navigation structure."
              phaseTag="Phase 1"
              routePath="/"
              futurePhases={["Shared command center orientation", "System-wide health snapshot", "Landing workflow for operators"]}
            />
          }
        />
        <Route
          path="/realtime"
          element={
            <PlaceholderPage
              title="Realtime Monitoring"
              description="Reserved for live camera operations, alert context, and active event coordination."
              phaseTag="Reserved for Phase 6"
              routePath="/realtime"
              futurePhases={["Live stream wall and focus view", "Realtime incident panels", "Operator escalation controls"]}
            />
          }
        />
        <Route
          path="/history"
          element={
            <PlaceholderPage
              title="Historical Analysis"
              description="Reserved for timeline review, retrieval workflows, and offline evidence handling."
              phaseTag="Reserved for Phases 7 and 8"
              routePath="/history"
              futurePhases={["Playback and scrubbing workspace", "Track search and filtering", "Export-oriented review tooling"]}
            />
          }
        />
        <Route
          path="/algorithm-lab"
          element={
            <PlaceholderPage
              title="Algorithm Lab"
              description="Reserved for experiment-facing algorithm evaluation once the platform data loop exists."
              phaseTag="Reserved for Phase 10"
              routePath="/algorithm-lab"
              futurePhases={["Model and tracker comparisons", "Run summaries and diagnostics", "Research-facing validation surfaces"]}
            />
          }
        />
        <Route
          path="/devices"
          element={
            <PlaceholderPage
              title="Device & Rule Management"
              description="Reserved for edge inventory, stream configuration, and rule lifecycle management."
              phaseTag="Reserved for Phases 3 and 9"
              routePath="/devices"
              futurePhases={["Device registry and status", "Zone and rule configuration", "Deployment-oriented configuration review"]}
            />
          }
        />
        <Route
          path="/system"
          element={
            <PlaceholderPage
              title="System Management"
              description="Reserved for platform settings, operational controls, and later administration tasks."
              phaseTag="Reserved for Phase 2 and later"
              routePath="/system"
              futurePhases={["Platform configuration surfaces", "Background job and service status", "Administrative controls and auditing"]}
            />
          }
        />
      </Route>
    </Routes>
  );
}
