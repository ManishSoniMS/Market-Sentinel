import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { buildCommand, parseVerb } from "../lib/commands";
import { renderApp } from "./app";

test("each optional argument combination builds the exact command", () => {
  const base = { ticker: "reliance", qty: "12", price: "1418" };
  expect(buildCommand("buy", base)).toBe("/buy RELIANCE 12 1418");
  expect(buildCommand("buy", { ...base, purpose: "invest" })).toBe("/buy RELIANCE 12 1418 invest");
  expect(buildCommand("buy", { ...base, date: "2026-12-20" })).toBe("/buy RELIANCE 12 1418 2026-12-20");
  expect(buildCommand("buy", { ...base, purpose: "invest", date: "2026-12-20" })).toBe("/buy RELIANCE 12 1418 invest 2026-12-20");
  expect(buildCommand("sell", { ...base, date: "2026-12-20" })).toBe("/sell RELIANCE 12 1418 2026-12-20");
  expect(buildCommand("deposit", { amount: "25000", currency: "INR" })).toBe("/deposit 25000");
  expect(buildCommand("withdraw", { amount: "50", currency: "USD" })).toBe("/withdraw 50 usd");
  expect(buildCommand("fx", {})).toBe("/fx");
  expect(buildCommand("alias", { ticker: "TATASIL.NS", symbol: "tatasilv.ns" })).toBe("/alias TATASIL.NS TATASILV.NS");
  expect(parseVerb("buy RELIANCE 12 1418 invest 2026-12-20")?.fields).toMatchObject({ purpose: "invest", date: "2026-12-20" });
});

test("Register stays off until the Python preview has loaded, then posts the command", async () => {
  const { sent } = renderApp("/ledger");
  const buy = await screen.findByRole("button", { name: "Buy" });
  await waitFor(() => expect(buy).toBeEnabled());
  fireEvent.click(buy);
  const register = screen.getByRole("button", { name: "Register" });
  expect(register).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Ticker"), { target: { value: "RELIANCE" } });
  fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: "12" } });
  fireEvent.change(screen.getByLabelText("Price per unit"), { target: { value: "1418" } });
  expect(register).toBeDisabled();
  expect(screen.getByTestId("command")).toHaveTextContent("/buy RELIANCE 12 1418");
  await waitFor(() => expect(register).toBeEnabled(), { timeout: 3000 });
  expect(screen.getByText("Preview from Python")).toBeInTheDocument();
  expect(sent.filter((s) => s.path === "/api/command")).toHaveLength(0);
  fireEvent.click(register);
  await waitFor(() => expect(sent.at(-1)).toEqual({ path: "/api/command", body: { text: "/buy RELIANCE 12 1418" } }));
});
