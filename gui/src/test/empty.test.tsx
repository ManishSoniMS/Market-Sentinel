import { screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { renderApp } from "./app";

test("data: null shows the empty state with the server's reason", async () => {
  renderApp("/reports/india");
  expect(await screen.findByText(/out\/report\.json not written yet/)).toBeInTheDocument();
});
