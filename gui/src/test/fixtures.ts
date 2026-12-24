/* One small, complete `data` per endpoint, in the shapes gui_api returns. */
import type {
  Compliance, Config, Health, Help, IpoData, IpoView, Jobs, Markets, Pipeline, Scorecard, Shadow, TaxData, ValueData,
} from "../types/screens";

export const IPO: IpoView = {
  name: "Acme Chemicals Ltd", open_date: "2026-12-22", close_date: "2026-12-24", listing_date: "2026-12-30",
  band_low: 134, band_high: 142, lot_size: 105, lot_cost_inr: 14910, affordable: false,
  budget_fit: "FUND WALLET FIRST", budget_reason: "Short by 17,374.", verdict: "NEUTRAL", analyst_verdict: "APPLY",
  gate_reason: "verdict capped",
  doc: { read: true, status: "ok", type: "RHP", date: "2026-12-16", facts_verified: 1, facts_total: 2, differs: 0, url: "https://example.test/rhp.pdf" },
  fact_groups: [{ title: "Issue", facts: [
    { label: "Total issue", value: "\u20b9400 Cr", verified: true, page: 96, quote: "aggregating up to 4,000.00 million" },
    { label: "Lot size", value: "105", verified: false, page: null, quote: "lot of 105", reason: "quote not found on the page" },
  ] }],
  peers: [], checks: [], risks: [], web_vs_doc: [], pre_ipo: [], pe_at_upper_band: 15.5, pe_from_document: true,
  pat: [{ period: "FY26", value: "\u20b958.2 Cr", margin_pct: 14.3 }], gmp: { value: 5.9, source: "example" },
  data_problems: [],
};

const value: ValueData = {
  screen: { as_of: "2026-12-24", how_to_read: "Every number here is Python's." },
  rows: [{ ticker: "AAA.NS", published: true, price: 100, fair_mid: 260, method: "trailing EPS", fair_as_of: "2026-12-24",
    margin_of_safety_pct: 61.5, tranches: { bought: 1, planned: 3, next: { level: 95, deadline: "2027-01-20", amount_inr: 900 } },
    verdict: "fair value likely distorted (+120%)", flags: ["fair value likely distorted"], notes: [] }],
  rebalance: [{ metal: "silver", current_pct: 8.2, target_pct: 0, line: "Reduce silver." }],
};
const ipo: IpoData = {
  ipos: [IPO], gates: [{ logged_on: "2026-12-23", name: "Old Ltd", verdict: "AVOID", verdict_final: "FUND WALLET FIRST", doc_check: { doc_status: "not_found" } }],
  open_applications: [{ id: 1, name: "Acme", amount_blocked: 14910, applied_on: "2026-12-22", release_by: "2026-12-29" }],
  budget: { max_application_inr: 20000, blocked_inr: 14910 },
};
const tax: TaxData = {
  fy: "2026-27", years: ["2026-27"], sales: 1, stcg_inr: 500, ltcg_inr: 0, crypto_inr: 0, crypto_losses_unusable: 0, allowance_limit: 125000,
  sales_rows: [{ id: "T3", date: "2026-12-01", ticker: "TCS.NS", qty: 1, price: 2500, currency: "INR", asset_class: "indian_equity", term: "short", gain_inr: 500, tax_added_inr: 100,
    lots: [{ buy_date: "2026-01-05", qty: 1, buy_price: 2000, held_days: 330, term: "short", gain_inr: 500 }] }],
  tax: { total_tax: 100, allowance_used: 0, allowance_left: 125000, unused_st_loss_carry: 0, unused_lt_loss_carry: 0, lines: {} },
  near_long_term: [{ ticker: "INFY.NS", qty: 2, days_to_long_term: 12, first_buy: "2026-01-05" }], near_days: 60,
};
const intl = { etf_premiums: [{ ticker: "MON100.NS", premium_pct: null, market_price: 100, verdict: "blocked" }] };
const compliance: Compliance = {
  status: { lrs_used_usd_this_fy: 100, lrs_limit_usd: 250000, lrs_headroom_usd: 249900, schedule_fa_required: true, foreign_position_count: 1, reporting_period: "calendar year 2026", itr_form: "ITR-2" },
  schedule_fa: {},
};
const scorecard: Scorecard = {
  groups: [{ epoch: "v2.8", market: "india", current: true, calls: 2, closed: 1, wins: 1, losses: 0, hit_rate_pct: 100, avg_return_pct: 4, expectancy_r: 1.2, r_distribution: [{ label: "1R to 2R", count: 1 }] }],
  invariants: [{ name: "Cumulative closed counts never shrink", ok: true }],
};
const few = (n: number) => ({ n, hit_rate_pct: null, avg_return_pct: null, note: `not enough data: ${n} of 20 closed calls` });
export const SHADOW: Shadow = {
  chart_shadow: { would_block: few(3), would_pass: { n: 25, hit_rate_pct: 52, avg_return_pct: 1.1, note: null }, recommendation: "keep shadowing" },
  checks: [{ check: "against_trend", would_block: few(2), would_pass: few(19) }],
  breadth_shadow: { days: 1, rows: [{ date: "2026-12-01", live: "BEARISH", shadow: "firm", next_return_pct: 1.4 }] }, min_group: 20,
};
const markets: Markets = {
  context: { indices: [{ index: "NIFTY", last: 25000, chg_1d_pct: 0.4 }], regimes: { india: { state: "BULLISH", detail: "above its averages" } } },
  usd_inr: 92.1, movers: { as_of: "2026-12-24", markets: {} }, week: null, earnings: null, events_ahead: [], news: null, official: null,
};
const pipeline: Pipeline = {
  shortlist: null,
  funnel_view: { date: "2026-12-24", regime: "BULLISH", cause: "judgment", stages: [{ key: "screened", label: "Shortlist", count: 29 }],
    pre_gate_groups: [{ reason: "stop too wide", tickers: [{ ticker: "BBOX.NS", why: "stop too wide" }] }], rejected_by_stage: {}, dropped_by_gate: {} },
  history: [{ key: "screened", label: "Shortlist", values: [30, 29], latest: 29 }],
  lessons: { check: { rows: [{ id: "L1", date: "2026-12-01", age_days: 23, stale: false, scoped: false, states: [], text: "Require a dated catalyst." }] } },
  brief: { as_of: "2026-12-24", chart_lines: ["AAA trend up"], nse_line: "breadth 1.2" }, lite_run: null,
};
export const JOBS: Jobs = {
  available: ["run_india", "run_us", "run_weekly", "resend", "tests", "doctor"].map((job) => ({
    job, confirm: job.startsWith("run_") ? "spend-pro-usage" : job === "resend" ? "send-telegram" : null,
    needs_name: false, allowed: true, estimate_min: job === "run_india" ? 15 : null,
  })),
  jobs: [{ id: "20261224-aa", job: "tests", status: "ok", exit_code: 0, started: "2026-12-24T10:00:00", ended: "2026-12-24T10:01:00" }],
};
const health: Health = {
  items: [{ key: "role", label: "Device role", status: "ok", value: "writer", fix: null }],
  files: [{ path: "out/report.json", mtime: null, age_h: null, status: "missing", fix: "bash scripts/run_daily.sh --force" }],
};
export const CONFIG: Config = {
  keys: [
    { key: "capital.investable_inr", value: 0, default: 0, source: "default", editable: true, type: "int", anchor: "your-capital" },
    { key: "decision_mode", value: "advise", default: "advise", source: "default", editable: true, type: "str", anchor: null },
  ],
  sections: [{ title: "Your capital", anchor: "your-capital", text: "capital: ..." }],
};
export const HELP: Help = { terminal_codes: ["ask", "des", "gp", "wei"], ask: { enabled: false, limit: 5, used: 0, left: 5 } };

export const ROUTES: Record<string, unknown> = {
  "/api/value": value,
  "/api/ipo": ipo,
  "/api/tax": tax,
  "/api/intl": intl,
  "/api/compliance": compliance,
  "/api/scorecard": scorecard,
  "/api/attribution": { diagnose: null, summary: null, weekly: null },
  "/api/shadow": SHADOW,
  "/api/markets": markets,
  "/api/help": HELP,
  "/api/pipeline": pipeline,
  "/api/jobs": JOBS,
  "/api/usage": { runs: [{ date: "2026-12-24", kind: "india", wall_s: 870, ok: true, stages: [{ name: "screener", s: 65 }] }] },
  "/api/logs": { logs: [{ name: "run_2026-12-24.log", bytes: 10, mtime: "2026-12-24T07:30:00" }] },
  "/api/health": health,
  "/api/config": CONFIG,
};
