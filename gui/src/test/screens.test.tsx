import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, test } from "vitest";
import { ipoCommand, ipoErrors } from "../screens/forms/IpoActions";
import { resetTerminal } from "../screens/Terminal";
import { typeError } from "../screens/Settings";
import { renderApp } from "./app";
import { HELP, ROUTES } from "./fixtures";

beforeEach(resetTerminal);

test("IPO facts show verified and unverified with page and quote", async () => {
  renderApp("/ipos?sel=ipo:Acme%20Chemicals%20Ltd", { routes: ROUTES });
  const inspector = await screen.findByRole("complementary", { name: "Inspector" });
  expect(await within(inspector).findByText("verified, page 96")).toBeInTheDocument();
  expect(inspector).toHaveTextContent("aggregating up to 4,000.00 million");
  expect(inspector).toHaveTextContent("unverified: quote not found on the page");
  expect(inspector).toHaveTextContent("unofficial, never a target");
});

test("past IPO verdicts read the fields the log writes", async () => {
  renderApp("/ipos", { routes: ROUTES });
  const table = await screen.findByRole("grid", { name: "Past IPO verdicts" });
  expect(table).toHaveTextContent("23 Dec 2026");
  expect(table).toHaveTextContent("AVOID");
  expect(table).toHaveTextContent("not found");
});

test("IPO actions build the Telegram command and check their fields", () => {
  expect(ipoCommand("allotted", { name: "Acme", qty: "105", price: "142" })).toBe("/ipo allotted Acme 105 142");
  expect(ipoErrors("applied", { name: "Acme Chemicals", amount: "0" })).toHaveProperty("name");
  expect(ipoErrors("applied", { name: "Acme", amount: "0" })).toHaveProperty("amount");
  expect(ipoErrors("doc", { name: "Acme Chemicals Ltd", url: "ftp://x" })).toHaveProperty("url");
  expect(ipoErrors("doc", { name: "Acme Chemicals Ltd", url: "https://x.test/a.pdf" })).toEqual({});
});

test("a shadow group under 20 shows the note instead of rates", async () => {
  renderApp("/shadow", { routes: ROUTES });
  expect(await screen.findByText("not enough data: 3 of 20 closed calls")).toBeInTheDocument();
  expect(screen.getByText("not enough data: 19 of 20 closed calls")).toBeInTheDocument();
  expect(screen.getByText(/never change live calls/)).toBeInTheDocument();
});

test("settings check the type and show the diff before writing", async () => {
  expect(typeError("int", "1.5")).toBeTruthy();
  expect(typeError("float", "abc")).toBeTruthy();
  expect(typeError("list", "{}")).toBeTruthy();
  const { sent } = renderApp("/settings", { routes: ROUTES });
  const field = await screen.findByLabelText("capital.investable_inr");
  fireEvent.change(field, { target: { value: "lots" } });
  fireEvent.click(screen.getByRole("button", { name: "Save capital.investable_inr" }));
  expect(await screen.findByText("A whole number")).toBeInTheDocument();
  expect(sent).toHaveLength(0);
  fireEvent.change(field, { target: { value: "5000" } });
  fireEvent.click(screen.getByRole("button", { name: "Save capital.investable_inr" }));
  const sheet = await screen.findByRole("dialog");
  expect(sheet).toHaveTextContent("+investable_inr: 5000");
  expect(sent.map((s) => s.body.preview)).toEqual([true]);
  fireEvent.click(within(sheet).getByRole("button", { name: "Write the file" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1].body).toEqual({ key: "capital.investable_inr", value: "5000" });
});

test("the terminal walks its history with up and down", async () => {
  renderApp("/terminal", { routes: ROUTES });
  const input = await screen.findByLabelText("Terminal command");
  for (const text of ["des TCS", "wei"]) {
    fireEvent.change(input, { target: { value: text } });
    fireEvent.submit(input.closest("form")!);
    await screen.findByRole("article", { name: `/${text}` });
    await waitFor(() => expect(screen.getByRole("button", { name: "Run" })).toBeEnabled());
  }
  fireEvent.keyDown(input, { key: "ArrowUp" });
  expect(input).toHaveValue("wei");
  fireEvent.keyDown(input, { key: "ArrowUp" });
  expect(input).toHaveValue("des TCS");
  fireEvent.keyDown(input, { key: "ArrowDown" });
  expect(input).toHaveValue("wei");
  fireEvent.keyDown(input, { key: "ArrowDown" });
  expect(input).toHaveValue("");
});

test("/ask is off when config turns it off", async () => {
  const { sent } = renderApp("/terminal", { routes: { ...ROUTES, "/api/help": HELP } });
  const input = await screen.findByLabelText("Terminal command");
  fireEvent.change(input, { target: { value: "ask TCS why" } });
  expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
  expect(screen.getAllByText(/terminal.ask_enabled is false/).length).toBeGreaterThan(0);
  fireEvent.submit(input.closest("form")!);
  expect(sent).toHaveLength(0);
});
