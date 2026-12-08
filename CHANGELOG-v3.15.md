# v3.15 — your real capital, "you decide" mode, and a loss diagnosis

`ruleset_version` is now **v2.7**. Ticket size now follows capital, which
changes the cost figures and so which ideas pass the net-profit gate. The
v2.6 sample is not discarded: it stays visible in the all-time and by-epoch
scorecard lines. If task 09 (which also changes selection) is done before the
first v2.7 call closes, it should run under the same v2.7.

## Problem
The system treated portfolio value (about Rs 24,000 invested) as the owner's
capital. A 10% slice came to Rs 2,400, below the Rs 3,000 ticket floor, and
Rs 2-3k orders cost about 1.3% round trip, so ideas that pass at a normal
ticket failed the net-profit gate. Money not yet invested was invisible, ideas
failed for reasons that are the owner's business, and there was no per-holding
answer to "is it the market or my picks?".

## Changed
- `plan.effective_capital()` (pure core `compute_capital`): one capital number
  with `capital.investable_inr` / `source` / `reserve_pct`. Written to
  `out/capital.json` by `plan.py capital` (run by `run_daily.sh`, `run_us.sh`).
- Call sites routed through it: `ipo.py` (`planning_capital()` replaces
  `portfolio_value()`; affordability, `your_capital_inr`), `intl.py`
  (`capital()`; `planned_allocation_pct`, `assumed_capital_inr` now a
  fallback), `costs.py` (ticket size, `rep["capital"]`), `plan.py` (deployment
  block uses the sized ticket), `risk.py` (stress and `planning_capital_inr`,
  `capital_pct` per scenario), `send_telegram.py` (header line, IPO and intl
  lines read the shared figure; stress line shows % of planning capital), and
  both analyst prompts (read `out/capital.json`, never compute capital).
- Ticket = capital x the idea's `alloc_pct`, floored at `min_ticket_inr`,
  capped at `max_alloc_pct_per_trade` / `_per_invest`; net maths run at that
  ticket (re-priced after the final `alloc_pct`).
- "You decide" mode: owner's-choice limits only flag (`alloc_flag`,
  `governor_flag`); quality failures become `near_misses` (best net R:R first,
  `max_near_misses`), rendered as YOUR CALL in both reports. Hard invariants
  never appear. `decision_mode: strict` restores the old behaviour.
- Near-misses are paper calls: `tier` column (`published` / `near_miss`) via
  the tracker migration; old rows become `published`; excluded from open
  calls, closed-this-week, the model book, attribution and the published
  scorecard; compared in `scorecard["near_misses"]` and the weekly review.
- "Or keep it" liquid-fund line on every idea (`plan.keep_it_baseline`,
  `costs.liquid_fund_rate_pct`, taxed at `intraday_slab_pct`).
- `attribution.py diagnose` and Telegram `/diagnose`; weekly block. `/card
  TICKER` renders a full card, marked NOT ENDORSED for near-misses.
- Config: `capital:`, `decision_mode`, `max_near_misses`,
  `costs.liquid_fund_rate_pct`; `investable_inr` ships as 0.
- Docs: `reference.md`, `portfolio-and-tax.md`, `reports.md`,
  `how-it-works.md`. Tests: 17 critical, all fixtures in temp dirs.

## Not changed
No quality gate was loosened; tax, FX and fee arithmetic are untouched (only
the ticket fed into them). Near-misses are shown, not endorsed.
