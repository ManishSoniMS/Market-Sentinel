# Task 09 — Stop sitting out recoveries, and add value investing

Prerequisite: `CLAUDE.md` Part B rules. Requires task 08 (one capital
number, `tier` column) to be done first.

---

## Why

From 30 Oct to mid-November 2026 the NIFTY 50 rose about 10% (≈23,050 →
≈25,500), its best month since November 2020, with foreign buying returning
and more than half of NIFTY stocks back above their 200-day averages. The
owner reports that the system kept saying no trade.

Every rule added to fix "buying the top in a falling market" (69.3% of calls
red on day one) also makes the system slow to re-enter a sharp rebound:

| Rule                                                                                           | Why it sits out a V-shaped recovery                                                                         |
|------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------|
| Regime = NIFTY vs a **50-day average** that must also be **rising** for BULLISH                | The 50DMA keeps falling for weeks after the bottom. Price above a falling 50DMA reads NEUTRAL, not BULLISH. |
| Lesson **L2** (lessons file): "regime flips on 50DMA reclaim plus Brent below $100 for a week" | A two-condition, one-week confirmation that lags further.                                                   |
| Lesson **L10**: bars "momentum chase"                                                          | In a recovery, everything worth buying is moving up.                                                        |
| **Patient-entry gate** (task 01): entry zone must sit 0.5 ATR **below** price                  | In a V-shaped rally there is no pullback below price, so zones never fill.                                  |
| Lesson **L6**: wait 5 sessions after results                                                   | The rally coincided with Q2 results season.                                                                 |

And there is no section built for value investing at all. "Invest" ideas
still go through the swing geometry gate (a target reachable in 90 days at
the stock's own volatility), which is the wrong test for a 1–3 year hold
bought because the business is cheap.

## Step 0 — Diagnose November from the real files

Before changing anything, for each trading day 30 Oct – today, read
`data/funnel.jsonl` and whatever `out/run_*.log` and reports still exist,
and produce a table: date, `regimes.india` state, NIFTY close, its 50DMA,
candidates considered, proposed, published, and the top blocking stage or
gate with its count. Then state which of the five rules above actually kept
the system out, with counts. If the logs for those days are gone, say so and
work from `funnel.jsonl` alone. Put this table in the changelog.

## Part A — A regime that notices recoveries

Keep `regime_mechanical` and the per-market `regimes` block, and add a
**RECOVERY** state, computed in `screener.py` per market from data it
already downloads:

- **Breadth**: share of that market's universe above its own 50-day average.
  The screener already has every name's price history; this costs nothing.
- **RECOVERY** when the index is above its 20-day **and** 50-day averages
  while the 50-day average is still falling, **or** breadth has crossed
  above `recovery_breadth_pct` (default 50) from below within the last
  `recovery_lookback` sessions (default 15), **or** the index's 10-session
  return exceeds `recovery_10d_return_pct` (default 5).
- States in order: BEARISH → RECOVERY → BULLISH, plus NEUTRAL. Write the
  breadth figure and which condition fired into `regimes.<market>`.

Config:

```yaml
regime:
  recovery_breadth_pct: 50
  recovery_lookback: 15
  recovery_10d_return_pct: 5
  patient_entry_x_atr_by_state:   # replaces the single value
    BEARISH: 0.5
    NEUTRAL: 0.5
    RECOVERY: 0.25
    BULLISH: 0.25
```

Keep `geometry.patient_entry_x_atr` as the fallback when a state is missing.
The 69.3% figure came from a falling tape; a smaller pullback requirement in
a rising one is a deliberate, measured change. Record the regime state on
every call (add a `regime_state` column via migrations) so the scorecard can
report day-one-red **by regime state** and show whether 0.25 was right.

In RECOVERY, swing longs are allowed at `recovery_alloc_multiplier` (default
0.75) of normal size; invest and value ideas at full size.

## Part B — Lessons that know when they apply

The lessons file is rewritten by the Sunday analyst. L2 and L10 were learned
in a falling market and are being applied in a rising one.

- In `analyst_prompt_weekly.md`, require every lesson to state the regime
  state(s) it was learned in, e.g. `L10 [2026-09-12, 4 cases, BEARISH]: …`,
  and to apply only in those states. Lessons without a state are treated as
  applying everywhere, and the Sunday run must add a state to each.
- In `analyst_prompt_daily.md` and `analyst_prompt_us.md`, when citing a
  lesson as a rejection reason, the analyst must confirm today's regime state
  is one the lesson applies to; otherwise the lesson cannot be the reason.
- Add `scripts/lessons.py check` (Python, no LLM): parses `data/lessons.md`,
  lists each lesson's date, evidence count, states, and age; flags any lesson
  older than 8 weeks with no re-confirmation (the rule already in the weekly
  prompt). Advisory test `lessons_are_dated_scoped_and_fresh` surfaces stale
  ones under 🔧 SYSTEM HEALTH.
- Do **not** edit `data/lessons.md` from code. The Sunday analyst owns it.

## Part C — A value section

### What "value" means here

A good business bought below what it is normally worth, held for 1–3 years,
exited because the reason for owning it broke — not because the price
touched a swing stop. Buying when others are fearful is the point, so the
BEARISH regime does **not** block value ideas. Size and staging do the risk
control instead.

### `scripts/value.py` — Python screens and computes

Universe: every India name in the screening universe (US optional, behind a
config flag). Inputs come from `lifecycle.py` dossiers. Building dossiers for
~440 names every day is too heavy for the phone, so:

- the **Sunday** run builds dossiers for the whole universe with a **7-day
  cache** for this purpose;
- daily runs reuse them, rebuilding only holdings, shortlist names, and
  companies that just reported (task 07 already bypasses the cache for
  those).

Screen (all thresholds in config `value:`):

- durability score ≥ `min_durability` (default 65);
- ROE ≥ `min_roe_pct` (15); debt/equity ≤ `max_de` (0.7) — **skip the D/E
  test for banks and NBFCs** (sector check), where leverage is the business;
- positive operating cash flow in each of the last 3 years if the dossier
  has it;
- valuation cheap or in line against its **own** 5-year median
  (`vs_own_history`), **and** at least one of: price ≥ `min_below_52w_high_pct`
  (15) below its 52-week high, or PEG < `max_peg` (1.2);
- exclude loss-making names and any dossier with `profit_jump_warning`.

For each survivor Python computes a **fair-value range**: latest EPS × own
5-year median P/E (low) and × sector median P/E (high), and the upside from
the current price to the range midpoint, after LTCG tax at 365 days (Indian
equity) using `plan.py` rates. Write `out/value.json`.

### The analyst judges

Add the value candidates to the analyst's inputs (both prompts). For each one
it seriously considers, it must answer:

- **Why is it cheap?** Name the reason the market is pricing in.
- **Value trap check:** is that reason temporary or permanent? (falling
  market share, disruption, governance, a debt problem → trap.)
- **Moat and management:** one line each, sourced.
- **Thesis-break condition:** a checkable sentence, e.g. "Exit if two
  consecutive quarters show revenue decline or margins below X%".
- It may adjust the fair-value range only with a stated reason. Python keeps
  the original next to it.

### The value card and its plan

New `section: "value"`, at most `max_value_ideas` (default 2) per run:

```
💎 VALUE · HDFCBANK.NS · durability 78/100
├ Price ₹1,640 · fair value ₹1,850–2,050 (own median P/E 18.7, sector 21.0)
├ Upside to midpoint +19% · after LTCG tax ≈ +17% · horizon 1–3 years
├ Why it's cheap: … · Trap risk: low — …
├ Buy in 3 parts: ₹6,000 now · ₹4,500 at ₹1,560 (−5%) · ₹4,500 at ₹1,475 (−10%) or in 30 days, whichever first
├ Exit if: …
└ Index alternative: NIFTY 50 index fund, same ₹15,000 in 3 parts
```

- **Tranches**: `value.tranches` (default `[0.4, 0.3, 0.3]`), each at a
  price level (`tranche_drops_pct`, default `[0, 5, 10]`) or after
  `tranche_days` (30), whichever comes first. Python computes the rupees
  from `effective_capital()` and `value.max_per_name_pct` (15).
- **No swing stop.** The geometry gate and stop caps do not apply to
  `section: "value"`. Replace them with `value_verdict()` in `costs.py`:
  dossier present, durability ≥ threshold, cheap vs own history, after-tax
  upside ≥ `min_upside_pct` (20), and the analyst supplied a thesis-break
  condition. Name it in `GATE_LABELS`/`gate_of()`.
- **Total cap**: value positions plus open value tranches ≤
  `value.max_total_pct` (40) of capital. This is an owner's-choice limit, so
  per task 08 it flags, it does not hide.
- **The index alternative line** is on every value card. For someone who
  expects the whole market to recover, an index fund bought in tranches is
  the lowest-risk way to own it; single stocks add company risk. Show its
  expense ratio from config. If a free source for NIFTY 50 P/E versus its own
  history works (niftyindices.com publishes historical P/E), add it; if not,
  omit that number and say why in the changelog.

### Commodities

Gold and silver have no earnings, so value screening does not apply to them.
Do not invent a "fair value" for a metal. Instead add `value.target_alloc`
in config, e.g. `{gold: 10, silver: 0}` (% of capital), and when the
holdings drift more than `rebalance_band_pct` (5 points) from it, show a
rebalance line with the rupee amount. The risk X-ray already shows the
owner's metals at ~40% of capital and ~52% of risk, so the honest
suggestion may be to reduce, not add. Python computes the rupees.

### Tracking

Value ideas are tracked with `setup: "value"` (task 07's column; add it if
task 07 has not run) and judged against NIFTY 50 over 3, 6 and 12 months
from each tranche's fill — **not** by hit rate on a target. The weekly
review shows the value book's return vs NIFTY since each entry. A tranche
counts as filled when the price reaches its level; the tracker records each
tranche separately.

## Epoch

Same `v2.7` as task 08 if no v2.7 call has closed yet (check the calls
table); otherwise bump to `v2.8`. Say which in the changelog.

## Tests (critical tier, fixtures only)

1. `regime_recovery_fires_on_breadth_cross`
2. `regime_recovery_fires_above_falling_50dma`
3. `regime_bearish_stays_bearish_without_any_trigger`
4. `breadth_is_share_of_universe_above_its_own_50dma`
5. `patient_entry_threshold_follows_regime_state`
6. `calls_record_regime_state`
7. `lesson_scope_parser_reads_states_and_dates` (lessons.py)
8. `value_screen_applies_every_threshold` — one fixture name per failing rule.
9. `value_screen_skips_de_for_banks`
10. `value_fair_value_range_and_after_tax_upside`
11. `value_tranches_sum_to_planned_amount`
12. `value_gate_replaces_geometry_for_value_section` — a value idea with a
    1–3 year target is not dropped by geometry, and is dropped without a
    thesis-break condition.
13. `value_gate_appears_in_the_funnel`
14. `value_ideas_not_blocked_by_bearish_regime`
15. `commodity_rebalance_line_only_outside_band`
16. `value_tranches_tracked_separately`
17. `prompts_require_lesson_scope_and_value_trap_check`

## Do not do these

- Do not delete or edit lessons from code.
- Do not let the analyst compute fair value, upside, tax, tranche amounts or
  breadth.
- Do not apply the swing geometry gate to value ideas, and do not remove it
  for any other section.
- Do not lower `min_durability` or `min_upside_pct` to make ideas appear.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/lessons.py check
python3 scripts/value.py           # after a Sunday-style full dossier build
bash scripts/run_daily.sh --force
```

Report: the Step 0 November table and which rule kept the system out, the
current regime state with its breadth figure, how many names pass the value
screen today, the value cards produced, and the lessons flagged as stale.

## Deliver

Full implementation, tests and output, changelog, and doc updates per the
`CLAUDE.md` impact map: `docs/how-it-works.md` (RECOVERY state, value
section, value gate), `docs/reports.md` (value card, rebalance line),
`docs/run-india.md` (Sunday full-universe dossier build),
`docs/reference.md` (config, `value.py`, `lessons.py`).