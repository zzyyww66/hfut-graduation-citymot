import { Navigate, Route, Routes } from "react-router-dom";

import { AppShell, SHELL_SECTIONS, type ShellSection } from "./layout/AppShell";
import { PlaceholderPage } from "./pages/PlaceholderPage";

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

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        {SHELL_SECTIONS.map((section) =>
          section.path === "/" ? (
            <Route
              key={section.path}
              index
              element={renderPlaceholderPage(section)}
            />
          ) : (
            <Route
              key={section.path}
              path={section.path}
              element={renderPlaceholderPage(section)}
            />
          ),
        )}
        <Route path="*" element={<Navigate replace to="/" />} />
      </Route>
    </Routes>
  );
}
