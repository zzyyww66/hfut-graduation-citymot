import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";

import App from "./App";

test("renders the six approved top-level sections", () => {
  render(
    <MemoryRouter
      future={{ v7_relativeSplatPath: true, v7_startTransition: true }}
    >
      <App />
    </MemoryRouter>,
  );

  const navigation = screen.getByRole("navigation");

  expect(within(navigation).getByText("Overview")).toBeInTheDocument();
  expect(within(navigation).getByText("Realtime Monitoring")).toBeInTheDocument();
  expect(within(navigation).getByText("Historical Analysis")).toBeInTheDocument();
  expect(within(navigation).getByText("Algorithm Lab")).toBeInTheDocument();
  expect(within(navigation).getByText("Device & Rule Management")).toBeInTheDocument();
  expect(within(navigation).getByText("System Management")).toBeInTheDocument();
});
