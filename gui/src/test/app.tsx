import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { App } from "../App";

export interface Sent { path: string; body: any }

const envelope = (data: unknown, extra = {}) => ({ ok: true, as_of: null, sources: [], data, ...extra });

export const LEDGER = {
  entries: [
    { id: "T2", kind: "trade", voided: false, text: "T2 BUY INFY", date: "2026-12-20", ticker: "INFY.NS", side: "BUY", qty: 2, price: 1500, value: 3000, currency: "INR", linked_id: "C3" },
    { id: "T1", kind: "trade", voided: false, text: "T1 BUY TCS", date: "2026-12-19", ticker: "TCS.NS", side: "BUY", qty: 1, price: 2000, value: 2000, currency: "INR", linked_id: "C1" },
  ],
};

/** The real App over a fake server. `routes` maps a path prefix to `data`. */
export function renderApp(at: string, { role = "writer", routes = {} as Record<string, unknown> } = {}) {
  const sent: Sent[] = [];
  const asked: string[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    if (init?.method !== "POST") asked.push(path);
    const reply = (doc: unknown) => ({ ok: true, status: 200, json: async () => doc });
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      sent.push({ path, body });
      if (path.startsWith("/api/plan/")) return reply({ ok: true, plan: { you_spend_inr: 17050, fees: { total: 34 }, fee_pct: 0.2, actually_invested_inr: 17016, quantity: 12, enough_held: true } });
      if (path === "/api/config/local") return reply({ ok: true, diff: "-investable_inr: 0\n+investable_inr: 5000", note: "rewritten" });
      return reply({ ok: true, html: `<b>Preview of ${body.id ?? body.text}</b>`, photo: null });
    }
    if (path === "/api/status") return reply(envelope({ role, version: "v3.26", listener: { alive: true }, health_warnings: [] }));
    // longest prefix first, so /api/ipo/why is not answered by /api/ipo
    const hit = Object.keys(routes).sort((a, b) => b.length - a.length).find((k) => path.startsWith(k));
    if (hit) return reply(envelope(routes[hit]));
    if (path.startsWith("/api/ledger")) return reply(envelope(LEDGER));
    return reply(envelope(null, { reason: "out/report.json not written yet \u2014 bash scripts/run_daily.sh --force" }));
  });
  const client = new QueryClient();
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[at]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, sent, asked };
}
