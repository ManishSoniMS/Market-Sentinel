import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { READER_REASON } from "../shell/context";
import { renderApp } from "./app";

test("on a reader every write control is disabled and says why", async () => {
  renderApp("/ledger", { role: "reader" });
  expect((await screen.findAllByText(READER_REASON)).length).toBeGreaterThan(0);
  const actions = await screen.findByRole("toolbar", { name: "Ledger actions" });
  const buttons = within(actions).getAllByRole("button");
  expect(buttons).toHaveLength(8);
  for (const button of buttons) {
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(READER_REASON);
  }
});
