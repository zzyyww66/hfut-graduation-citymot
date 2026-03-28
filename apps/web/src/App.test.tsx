import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test } from "vitest";

import App from "./App";

const REQUIRED_SECTIONS = [
  { path: "/", label: "Overview" },
  { path: "/realtime", label: "Realtime Monitoring" },
  { path: "/history", label: "Historical Analysis" },
  { path: "/algorithm-lab", label: "Algorithm Lab" },
  { path: "/devices", label: "Device & Rule Management" },
  { path: "/system", label: "System Management" },
] as const;

function renderApp(initialEntries: string[]) {
  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
      initialEntries={initialEntries}
    >
      <App />
    </MemoryRouter>,
  );
}

describe("frontend shell routes", () => {
  test("renders the six approved top-level sections in navigation", () => {
    renderApp(["/"]);

    const navigation = screen.getByRole("navigation");

    expect(within(navigation).getByText("Overview")).toBeInTheDocument();
    expect(
      within(navigation).getByText("Realtime Monitoring"),
    ).toBeInTheDocument();
    expect(
      within(navigation).getByText("Historical Analysis"),
    ).toBeInTheDocument();
    expect(within(navigation).getByText("Algorithm Lab")).toBeInTheDocument();
    expect(
      within(navigation).getByText("Device & Rule Management"),
    ).toBeInTheDocument();
    expect(within(navigation).getByText("System Management")).toBeInTheDocument();
  });

  test.each(REQUIRED_SECTIONS)(
    "resolves $path to the $label placeholder page",
    ({ path, label }) => {
      renderApp([path]);

      expect(
        screen.getByRole("heading", { level: 1, name: label }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { level: 2, name: label }),
      ).toBeInTheDocument();
      expect(screen.getByText(path, { selector: "code" })).toBeInTheDocument();
      expect(
        screen.getByText("This section is intentionally a placeholder in Phase 1."),
      ).toBeInTheDocument();
      expect(screen.getByText("What lands here later")).toBeInTheDocument();
    },
  );

  test("falls back to the overview placeholder on unknown URLs", () => {
    renderApp(["/unknown-route"]);

    expect(
      screen.getByRole("heading", { level: 1, name: "Overview" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("This section is intentionally a placeholder in Phase 1."),
    ).toBeInTheDocument();
    expect(screen.getByText("/", { selector: "code" })).toBeInTheDocument();
  });
});
