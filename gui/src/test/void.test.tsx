import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { renderApp } from "./app";

async function openVoid() {
  const app = renderApp("/ledger");
  const cell = await screen.findByText("INFY.NS");
  await waitFor(() => expect(screen.getByRole("button", { name: "Buy" })).toBeEnabled());
  fireEvent.contextMenu(cell.closest("tr")!);
  fireEvent.click(screen.getByRole("menuitem", { name: "Void" }));
  await screen.findByText("Preview of T2");
  return app;
}

test("void previews first, then confirms with confirm: true", async () => {
  const { sent } = await openVoid();
  expect(sent).toEqual([{ path: "/api/ledger/void", body: { id: "T2", confirm: false } }]);
  expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "Void entry" }));
  await waitFor(() => expect(sent.at(-1)?.body).toEqual({ id: "T2", confirm: true }));
});

for (const how of ["Escape", "Cancel"]) {
  test(`${how} closes the alert and posts nothing more`, async () => {
    const { sent } = await openVoid();
    if (how === "Cancel") fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    else fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(sent).toHaveLength(1);
  });
}
