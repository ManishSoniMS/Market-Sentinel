/* Shapes of the v3.27 endpoints. Same rule as api.ts: fields written by a
   model or an older run may be missing. */
import type { Dict, Intl, Regime } from "./api";

type N = number | null | undefined;
type S = string | null | undefined;

export interface ValueRow {
  ticker: string; name?: S; published: boolean; price?: N; price_as_of?: S;
  fair_low?: N; fair_mid?: N; fair_high?: N; method?: S; fair_as_of?: S;
  margin_of_safety_pct?: N; after_tax_upside_pct?: N;
  tranches: { bought: number; planned: number; next: { level?: N; deadline?: S; amount_inr?: N } | null };
  verdict?: S; flags: string[]; notes: string[];
}
export interface ValueData {
  screen: { as_of?: string; how_to_read?: string } | null;
  rows: ValueRow[];
  rebalance: { metal?: string; current_pct?: number; target_pct?: number; action?: string; amount_inr?: number; line?: string }[];
}

export interface Fact { label: string; value: string; verified: boolean; page?: N; quote?: S; reason?: S }
export interface IpoView {
  name: string; exchange?: S; open_date?: S; close_date?: S; listing_date?: S;
  band_low?: N; band_high?: N; lot_size?: N; lot_cost_inr?: N;
  affordable?: boolean; budget_fit?: S; budget_reason?: S;
  verdict?: S; analyst_verdict?: S; gate_reason?: S;
  doc: { read: boolean; status?: S; reason?: S; type?: S; date?: S; url?: S; matched_name?: S; facts_verified?: N; facts_total?: N; differs?: N };
  fact_groups: { title: string; facts: Fact[] }[];
  peers: { name?: string; eps?: N; pe?: N; ronw?: N; page?: N; status?: string; reason?: string }[];
  checks: { name: string; status: string; detail?: string }[];
  risks: { text: string; status?: string; page?: N }[];
  web_vs_doc: { key: string; status: string; document?: unknown; web?: unknown; source?: string }[];
  pre_ipo: { date?: string; price?: N; markup_pct?: N; page?: N; flag?: boolean }[];
  pe_at_upper_band?: N; pe_from_document: boolean;
  pat: { period: string; value: string; margin_pct?: N }[];
  gmp: { value: number; source: string } | null;
  thesis?: S; red_flags?: S; what_would_change_it?: S; data_problems: string[];
}
export interface IpoData {
  ipos: IpoView[];
  gates: Dict<any>[];
  open_applications: { id?: number; name: string; amount_blocked: number; applied_on: string; release_by: string }[];
  budget: { max_application_inr: number; blocked_inr: number };
}

export interface Sale {
  id: string; date: string; ticker: string; qty: number; price: number; currency: string; asset_class: string;
  term: "short" | "long" | "mixed"; gain_inr: number; tax_added_inr: number;
  lots: { buy_date: string; qty: number; buy_price: number; held_days: number; term: string; gain_inr: number }[];
}
export interface TaxData {
  fy: string; years: string[]; sales: number; sales_rows: Sale[];
  stcg_inr: number; ltcg_inr: number; crypto_inr: number; crypto_losses_unusable: number;
  allowance_limit: number;
  tax: { total_tax: number; allowance_used: number; allowance_left: number; unused_st_loss_carry: number; unused_lt_loss_carry: number; lines: Dict<{ taxable: number; rate_pct: number; tax: number }> };
  near_long_term: { ticker: string; qty: number; days_to_long_term: number; first_buy?: string }[];
  near_days: number;
}

export interface Route {
  route: string; example?: string; affordable?: boolean; total_first_year_inr?: number; total_first_year_pct?: number;
  premium_risk_inr?: number; min_investment_inr?: number; tax?: string; warning?: string;
}
export interface Compliance {
  status: {
    lrs_used_usd_this_fy: number; lrs_limit_usd: number; lrs_headroom_usd: number;
    schedule_fa_required: boolean; foreign_position_count: number; reporting_period: string;
    itr_form: string; itr_due_date?: string; days_to_itr_due?: N; reminder_active?: boolean;
  };
  schedule_fa: Dict<any>;
}
export type IntlData = Intl;

export interface ScoreGroup {
  epoch: string; market: string; current: boolean; calls: number; closed: number; wins: number; losses: number;
  hit_rate_pct: number | null; avg_return_pct: number | null; expectancy_r: number | null;
  r_distribution: { label: string; count: number }[];
}
export interface Scorecard {
  groups: ScoreGroup[];
  invariants: { name: string; ok: boolean; detail?: string | null }[] | null;
  week_ending?: S;
}

export interface Gated { n: number; hit_rate_pct: number | null; avg_return_pct: number | null; note: string | null }
export interface Shadow {
  chart_shadow: { would_block: Gated; would_pass: Gated; recommendation: string };
  checks: { check: string; would_block: Gated; would_pass: Gated }[];
  breadth_shadow: { days: number; rows: { date: string; live: string; shadow: string; next_return_pct: number | null }[] };
  min_group: number;
}

export interface Mover { ticker: string; chg_1d_pct: number; volume_x: number; close: number }
export interface Markets {
  context: {
    date?: string; indices?: { index: string; last: number; chg_1d_pct?: number; chg_1w_pct?: number }[];
    commodities?: { commodity: string; last_usd: number; chg_1d_pct?: number; chg_1m_pct?: number }[];
    crypto?: { coin: string; price_usd: number; chg_24h_pct?: number; chg_30d_pct?: number }[];
    regimes?: Dict<Regime>;
  } | null;
  usd_inr?: N;
  movers: { as_of?: string; markets: Dict<{ names: number; gainers: Mover[]; losers: Mover[]; spikes: Mover[] }> } | null;
  week: { calendar?: { day?: string; event?: string; market?: string; holding?: boolean }[] } | null;
  earnings: { upcoming?: { ticker: string; date?: string; timing?: string }[] } | null;
  events_ahead: { date?: string; event?: string; region?: string }[];
  news: {
    clusters?: { headline: string; sources?: number; channels?: string[]; india_sectors?: string[]; us_sectors?: string[]; holdings?: string[]; age_h?: number; tone?: number; links?: { source: string; url: string }[] }[];
    geopolitics?: { available?: boolean; note?: string; queries?: { name: string; tone?: number; error?: string }[] };
  } | null;
  official: {
    date?: string; sources?: Dict<{ status: string; why?: string; url?: string; notes?: string[] }>;
    close_check?: { ticker: string; exchange_close: number; yahoo_close: number; diff_pct: number }[];
    corporate_actions?: Dict<Dict<string | number>[]>;
    nse?: { status?: string; context?: Dict<number | string | null> };
  } | null;
}

export interface FunnelView {
  date?: string; regime?: string; cause?: string;
  stages: { key: string; label: string; count: number }[];
  pre_gate_groups: { reason: string; tickers: { ticker: string; why: string }[] }[];
  rejected_by_stage: Dict<number>; dropped_by_gate: Dict<number>;
}
export interface Pipeline {
  shortlist: any;
  funnel_view: FunnelView | null;
  history: { key: string; label: string; values: number[]; latest: number }[] | null;
  lessons: { check: { rows: { id: string; date?: S; age_days?: N; stale: boolean; scoped: boolean; states: string[]; text: string }[] } } | null;
  brief: { as_of?: string; chart_lines?: string[] | null; nse_line?: S; world?: unknown } | null;
  lite_run: Dict<unknown> | null;
}

export interface JobRecord { id: string; job: string; status: string; exit_code: number | null; started: string; ended: string | null }
export interface Jobs {
  available: { job: string; confirm: string | null; needs_name: boolean; allowed: boolean; estimate_min: number | null }[];
  jobs: JobRecord[];
}
export interface UsageRun {
  date: string; kind: string; wall_s?: number; ok?: boolean;
  stages?: { name: string; s: number }[];
  claude?: { turns?: number; tokens?: number };
}

export interface Health {
  items: { key: string; label: string; status: "ok" | "stale" | "failed" | "missing" | "capped"; value: string; fix: string | null }[];
  files: { path: string; mtime: string | null; age_h: number | null; status: "ok" | "stale" | "missing"; fix: string }[];
}

export interface ConfigKey { key: string; value: unknown; default: unknown; source: "local" | "default"; editable: boolean; type: string; anchor: string | null }
export interface Config { keys: ConfigKey[]; sections: { title: string; anchor: string; text: string }[] }

export interface Help {
  terminal_codes: string[];
  ask: { enabled: boolean; limit: number; used: number; left: number; model?: string };
}
