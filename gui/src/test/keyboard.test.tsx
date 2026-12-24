import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { renderApp } from "./app";

test("arrows move the row, Enter opens the inspector, Escape closes it", async () => {
  renderApp("/ledger");
  const first = (await screen.findByText("INFY.NS")).closest("tr")!;
  const second = screen.getByText("TCS.NS").closest("tr")!;
  first.focus();
  fireEvent.keyDown(first, { key: "ArrowDown" });
  expect(second).toHaveFocus();
  fireEvent.keyDown(second, { key: "Enter" });
  expect(await screen.findByRole("complementary", { name: "Inspector" })).toHaveTextContent("T1");
  expect(second).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull());
});
