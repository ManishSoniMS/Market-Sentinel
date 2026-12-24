/* Shapes of scripts/gui_api.py responses. The pipeline's files are written by
   a model and by Python, so most fields are optional: a missing one must cost
   one line on screen, never the screen. */
export interface Source { path: string; mtime: string; age_h: number; stale: boolean }

export interface Envelope<T> {
  ok: true;
  as_of: string | null;
  sources: Source[];
  data: T | null;
  reason?: string;
  missing?: string[];
  date?: string | null;
  archive_dates?: string[];
  fetched?: boolean;
  note?: string | null;
}

export type Dict<T = unknown> = Record<string, T>;
type N = number | null | undefined;
type S = string | null | undefined;

export interface Idea {
  ticker: string; name?: S; section?: S; action?: S; currency?: S; setup?: S;
  entry_zone?: N[] | null; stop_loss?: N; target_1?: N; target_2?: N;
  current_price?: N; delta_to_entry_pct?: N; delta_to_target_pct?: N;
  risk_reward?: N; net_risk_reward?: N; net_target_pct?: N; gross_target_pct?: N;
  breakeven_move_pct?: N; tax_rate_applied_pct?: N; hold_days?: N; horizon?: S;
  alloc_pct?: N; min_amount_inr?: N; risk_tier?: S; valuation?: S; valuation_basis?: S;
  thesis?: S; catalysts?: S; risks?: S; sentiment?: S; alloc_flag?: S;
  swap_suggestion?: S; governor_flag?: S; off_groww?: boolean; verify_on_groww?: boolean;
  deployment?: Dict<number | boolean | null> | null;
  money?: Dict<number> | null;
  keep_it?: { days: number; amount_inr: number; after_tax_inr: number } | null;
  lifecycle?: { past?: Dict<string>; present?: Dict<string>; future?: Dict<string>; data_gap?: string } | null;
  value?: ValueBlock | null;
  why_cheap?: S; trap_risk?: S; trap_reason?: S; moat?: S; management?: S;
  thesis_break?: S; value_cap_flag?: S;
}

export interface ValueBlock {
  durability?: N; price?: N; fair_low?: N; fair_high?: N; own_median_pe?: N; sector_pe?: N;
  cyclical?: boolean; eps_used?: N; adjusted?: boolean; upside_pct?: N; after_tax_upside_pct?: N;
  original_fair?: { low?: N; high?: N } | null; adjust_reason?: S;
  tranches?: { amount_inr: number; level?: number; drop_pct?: number }[];
  tranche_days?: N; planned_inr?: N;
  index_alt?: { amount_inr?: N; tranches?: N; expense_ratio_pct?: N } | null;
}

export interface NearMiss extends Idea { failed_gate?: S; failed_rule?: S; idea?: Idea }

export interface Report {
  date?: string; session?: string; regime?: string; us_regime?: string; macro_today?: string;
  india_regime_note?: string; no_trade_day?: boolean; portfolio_note?: string;
  exit_alerts?: { ticker: string; reason?: string }[];
  governor?: { open_count?: number; cap?: number };
  wallet?: { balances?: Dict<number> };
  holdings_review?: Review[];
  results_block?: ResultRow[];
  results_unaddressed?: { ticker: string }[];
  earnings_blind?: boolean;
  funnel?: Funnel;
  rejected_candidates?: { ticker?: string; stage?: string; reason?: string }[];
  ideas?: Idea[];
  near_misses?: NearMiss[];
  watchlist?: { ticker: string; note?: string }[];
  world?: WorldRow[];
}
export interface Review { ticker: string; verdict?: string; reason?: string; tax_note?: string; thesis_still_intact?: string }
export interface WorldRow { event?: string; channel?: string; effect?: string }
export interface Funnel {
  cause?: string; regime?: string; screened?: number; considered?: number; proposed?: number;
  published?: number; dropped_by_gate?: Dict<number>;
}
export interface ResultRow {
  ticker: string; quarter?: S; revenue_growth_pct?: N; op_profit_growth_pct?: N; pat_growth_pct?: N;
  profit_from?: S; reacted?: boolean; ret_pct?: N; ret_atr?: N; volume_x?: N; rel_ret_pct?: N;
  sessions_since?: N; stance?: S; quality_reason?: S; held?: boolean; filed_flags?: string[];
}

export interface Capital { capital_inr?: number; invested_inr?: number; cash_inr?: number | null; unallocated_inr?: number; source?: string; how?: string }

export interface IpoEntry {
  name: string; open_date?: S; close_date?: S; listing_date?: S; verdict_final?: S; verdict?: S;
  affordability_reason?: S; price_band_low?: N; price_band_high?: N; lot_size?: N; lot_cost_inr?: N;
  pct_of_your_portfolio?: N; doc_status?: S; doc_check?: { doc_status?: S } | null;
  gmp?: N; gmp_source?: S; gmp_implied_gain_pct?: N; net_listing_gain_pct?: N; thesis?: S; red_flags?: S;
  funds_blocked_inr?: N; allotment_probability?: N; data_problems?: string[];
}

export interface Blocks {
  archived: boolean;
  notices: string[];
  stage_labels: Dict<string>;
  gate_labels: Dict<string>;
  world_channels: Dict<string>;
  capital?: Capital;
  news_blind?: boolean;
  cheap_etfs?: { ticker: string; premium_pct: number }[];
  ipo?: { ipos?: IpoEntry[]; max_application_inr?: number; auto_released?: { name?: string }[] } | null;
  rebalance?: { line?: string }[];
  us_session?: Dict<string | number | boolean> | null;
  intl?: Intl | null;
  compliance?: { status?: Dict<string | number | boolean>; schedule_fa?: { holdings?: Dict<string | number>[] } } | null;
  attribution?: Dict<any> | null;
  diagnose_summary?: string[];
  risk?: Dict<any> | null;
  events_ahead?: { events?: { date?: string; event?: string; region?: string }[]; stale?: boolean } | null;
  health_verdict?: string;
  funnel_verdict?: string;
}

export interface Intl {
  amount_modelled_inr?: number; planned_allocation_pct?: number; recommended_route?: string; premium_blocked?: boolean;
  routes?: { route: string; affordable?: boolean; total_first_year_inr?: number; total_first_year_pct?: number; premium_risk_inr?: number; min_investment_inr?: number }[];
  etf_premiums?: { ticker: string; premium_pct?: number | null; market_price?: number; nav?: number; verdict?: string; loss_if_premium_closes_pct?: number }[];
}

export interface ReportData { report: any; scorecard?: any; blocks: Blocks }

export interface Status {
  role: "reader" | "writer"; version: string | null; commit: string | null;
  market_status: MarketStatus | null;
  run_lock: { pid: number | null; alive: boolean };
  listener: { alive: boolean };
  health_warnings: string[];
  stale_hours: number;
  about?: { build_hash: string | null; pid: number; token_path: string; disclaimer: string };
}
export interface MarketStatus {
  date?: string; nse_open_today?: boolean; us_open_today?: boolean;
  us_session?: { open_ist?: string; close_ist?: string; open_ist_iso?: string; early_close?: boolean; trading_day?: boolean };
}

export interface Regime { state?: string; detail?: string; index?: string; pct_from_50dma?: number; breadth_pct?: number; carried_from?: string }

export interface NearCall {
  id: number; ticker: string; market: string; status: string; last_price: number; currency: string;
  nearest: "stop" | "target"; level: number; distance_pct: number; distance_atr: number | null; updated?: string;
}

export interface Today {
  market_status: MarketStatus | null;
  regimes: { live?: Dict<Regime>; mechanical?: Regime | null; shadow_breadth?: string | null } | null;
  indices: { index: string; last: number; chg_1d_pct?: number; chg_1w_pct?: number }[] | null;
  reports: Dict<{ date?: string; no_trade_day?: boolean; ideas: number; value_cards: number; near_misses: number; exit_alerts: number } | null>;
  portfolio: { totals: Dict<Totals>; day_change: DayChange } | null;
  capital: Capital | null;
  open_calls: Dict<number> | null;
  open_calls_by_market: Dict<number> | null;
  nearest_calls: NearCall[] | null;
  last_runs: { kind: string; date?: string; ok?: boolean; wall_s?: number; turns?: number }[] | null;
  ipos: IpoEntry[] | null;
  events: { date: string; event?: string; region?: string }[];
  health: { warnings: string[]; self_update: { line?: string } | null };
}

export interface Totals { invested: number; value: number; positions: number; unpriced: number; unrealized: number; unrealized_pct: number | null }
export interface DayChange { as_of: string | null; missing: string[]; by_currency: Dict<{ change: number; change_pct: number | null }> }

export interface Position {
  ticker: string; purpose?: string; qty: number; avg_cost: number; invested: number; currency: string;
  first_buy?: string; days_held?: number; days_to_ltcg?: number; last_price?: number | null;
  price_source?: string; price_as_of?: string | null; market_value?: number | null;
  unrealized_pct?: number | null; unrealized_amt?: number | null;
  ipo_listing_window?: boolean; ipo_trading_days_held?: number;
  lot_rows?: { date: string; qty: number; price: number; purpose?: string }[];
}
export interface Portfolio {
  positions: Position[];
  totals: Dict<Totals>;
  day_change: DayChange;
  wallet: { balances?: Dict<number>; allowance_left_inr?: number; fy?: string };
  realized_fy: { fy: string; sales: number; inr: number };
  allocation: { by_holding: { label: string; weight_pct: number }[]; by_market: { label: string; weight_pct: number }[]; usd_inr: number | null };
  unresolved_prices: string[];
  prices: string;
}

export interface Call {
  id: number; pub_date: string; section?: string; ticker: string; name?: string; market: string; currency?: string;
  entry_lo?: number; entry_hi?: number; entry_fill?: number | null; stop_loss?: number | null; target_1?: number | null;
  status: string; pct_return?: number | null; r_multiple?: number | null; days_held?: number | null;
  chart_setup?: string | null; ruleset_version?: string | null; close_date?: string | null; close_price?: number | null;
  exit_reason?: string | null; trigger_date?: string | null; adjustments?: Dict<string | number>[];
}
export interface CallSummary { calls: number; closed: number; wins: number; losses: number; hit_rate_pct: number | null; avg_return_pct: number | null; expectancy_r: number | null }
export interface Calls { calls: Call[]; epochs: string[]; summary: Dict<CallSummary>; current_epoch: string | null }

export interface LedgerEntry {
  id: string; kind: "trade" | "cash" | "ipo"; voided: boolean; text: string; date?: string; ticker?: string; side?: string;
  qty?: number; price?: number; value?: number; amount?: number; currency?: string; linked_id?: string | null;
  type?: string; name?: string; note?: string; purpose?: string; status?: string;
}

export interface Chart {
  close?: number; atr?: number; trend?: string; setup?: string; rsi?: number; squeeze?: boolean; breakout?: boolean;
  room_to_resistance_atr?: number | null; extension_atr?: number; rs20?: number; rs60?: number; pos_52w?: number;
  volume_balance?: number; divergence?: string | null; sessions?: number;
  support?: Level[]; resistance?: Level[];
}
export interface Level { price: number; touches: number; atr_away?: number }
export interface Bar { date: string; open: number; high: number; low: number; close: number; volume: number; dma20: number | null; dma50: number | null; dma200: number | null }
export interface IdeaDetail {
  ticker: string; idea: Idea | null; near_miss: NearMiss | null; chart: Chart | null; chart_line: string | null;
  dossier: Dict<any> | null; research: { summary?: string; key_facts?: string[]; sources?: string[]; as_of?: string } | null;
  news: { headline: string; age_h?: number; links?: { source: string; url: string }[] }[];
  pre_gate: { market: string; kept: boolean; why?: string | null } | null;
  chart_shadow: Dict<string | number | null> | null;
}
