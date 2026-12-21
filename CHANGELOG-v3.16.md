# v3.16 — stop sitting out recoveries, and add value investing

**Epoch: stays `v2.7`.** No v2.7 call exists yet in `data/calls.db` (the
newest rows are v2.6), so there is no closed v2.7 sample to protect. Task 08
and this task are measured together under v2.7. The regime-state column lets
the scorecard split the sample anyway.

## Step 0 — what actually kept the system out in November

Source: `data/funnel.jsonl` (the per-call run logs do not keep the analyst's
rejections; only today's `rejected_candidates` survive on disk). NIFTY close
is the previous session's, as the 07:15 run sees it; 50DMA slope is 5 days.
`regime` is the funnel's recorded regime at run time.

| Date  | Regime  | NIFTY  | 50DMA          | Considered | Proposed | Published | Top blockers (count)                                                    |
|-------|---------|--------|----------------|------------|----------|-----------|-------------------------------------------------------------------------|
| 10-30 | BEARISH | 22,937 | 23,277 falling | 5          | 0        | 0         | catalyst 3, other 1                                                     |
| 11-02 | BEARISH | 23,053 | 23,255 falling | 5          | 0        | 0         | news 1, geometry 1, theme cap 1                                         |
| 11-03 | NEUTRAL | 23,441 | 23,242 falling | 5          | 0        | 0         | other 1, sector cap 1, regime 1                                         |
| 11-04 | NEUTRAL | 23,811 | 23,234 falling | 6          | 1        | 1         | theme cap 2, catalyst 1                                                 |
| 11-05 | NEUTRAL | 23,961 | 23,228 falling | 5          | 0        | 0         | geometry 2, other 2, lesson 1                                           |
| 11-06 | NEUTRAL | 24,537 | 23,234 falling | 6          | 1        | 0         | geometry 2, lesson 1, net R:R gate 1                                    |
| 11-10 | BULLISH | 25,045 | 23,265 rising  | 1          | 0        | 0         | other 1                                                                 |
| 11-11 | BULLISH | 25,045 | 23,265 rising  | 6          | 1        | 1         | lesson 2, news 1, geometry 1                                            |
| 11-12 | BULLISH | 25,255 | 23,288 rising  | 8          | 3        | 1         | valuation 2, geometry 2, regime 1, post-earnings gate 1, net R:R gate 1 |
| 11-13 | BULLISH | 25,299 | 23,311 rising  | 5          | 0        | 0         | catalyst 1, lesson 1, valuation 1, regime 1                             |
| 11-16 | BULLISH | 25,144 | 23,332 rising  | 6          | 1        | 0         | geometry 2, lesson 1, stop-cap gate 1                                   |
| 11-17 | BULLISH | 25,291 | 23,356 rising  | 5          | 0        | 0         | other 2, catalyst 1, valuation 1                                        |
| 11-18 | BULLISH | 25,387 | 23,386 rising  | 6          | 1        | 0         | geometry 1, valuation 1, net R:R gate 1                                 |
| 11-19 | BULLISH | 25,228 | 23,413 rising  | 7          | 2        | 1         | theme cap 2, news 1, post-earnings gate 1                               |
| 11-23 | BULLISH | 25,801 | 23,486 rising  | 5          | 0        | 0         | lesson 2, news 2, catalyst 1                                            |
| 11-24 | BULLISH | 25,350 | 23,520 rising  | 3          | 0        | 0         | other 3                                                                 |
| 11-25 | BULLISH | 25,350 | 23,520 rising  | 5          | 0        | 0         | lesson 2, valuation 2, news 1                                           |

Totals 30 Oct to 25 Nov (17 runs, 7 published): analyst rejections by stage
were other 17, **lesson 15**, geometry 11, catalyst 10, news 9, valuation 7,
theme/sector cap 6, **regime 4**; code gates removed net R:R 3, post-earnings
2, stop cap 1.

Which of the five suspected rules kept the system out:

- **Regime (50DMA that must also be rising): no, barely.** The mechanical
  regime read BEARISH only on 30 Oct and 2 Nov, NEUTRAL on 3-6 Nov (four
  sessions, price above a falling 50DMA), and BULLISH from 10 Nov. The
  analyst cited "regime" in 4 of 79 rejections. The premise that the regime
  lagged for weeks is not what the files show; it lagged four sessions.
- **L2 (regime flip needs 50DMA reclaim plus Brent below $100): partly.**
  It is mentioned in 10 of the run logs and is a "lesson" rejection reason; it
  is the lesson most plausibly behind regime-flavoured rejections.
- **L10 (momentum chase): not testable.** It no longer exists in the file
  (deleted 13 Nov), and no log carries it.
- **Patient-entry gate (task 01): never fired.** There is no
  `patient_entry` entry in `dropped_by_gate` on any of the 17 days. It did
  its work earlier: calls with zones that never fill expire silently, which
  the funnel does not count.
- **L6 (wait 5 sessions after results): some.** Mentioned in four logs; the
  post-earnings gate removed 2 ideas on 12 and 19 Nov.

The biggest single blocker was **lessons (15), then analyst-side geometry
(11), "wait for a dated catalyst" (10) and news (9)**, driven mostly by L1
(a named, dated catalyst is mandatory). L1 and L2 carried no regime scope, so
they applied unchanged in a rising market; that is what Part B fixes. Breadth
was not measured then, so it cannot be tabulated for those days.

## Changed

- **RECOVERY regime** (`screener.py`: `above50_flags`, `breadth_series`,
  `classify_regime`). Breadth is computed from the price history the screener
  already downloads (the screens now run before the context is written).
  States: BEARISH, RECOVERY, BULLISH, NEUTRAL. `breadth_pct` and
  `recovery_triggers` are recorded in `regimes.<market>`.
- `costs.py`: `patient_entry_x(state)` reads
  `regime.patient_entry_x_atr_by_state` (fallback
  `geometry.patient_entry_x_atr`); swing longs in RECOVERY are sized x0.75;
  every idea records `regime_state`.
- `tracker.py`: `regime_state` column (migration; old rows NULL); `value_tranches`
  table; `log_value`, `fill_decision`, `evaluate_value`, `value_book`,
  `bench_return`. `attribution.py` reports day-one red by regime state;
  `scorecard.py` carries the value book.
- `lessons.py` (new): `parse_lessons`, `applies_in`, `check`; advisory test
  `lessons_are_dated_scoped_and_fresh`. It never edits `data/lessons.md`. Every
  lesson on file is currently unscoped, so the advisory warning shows until
  the Sunday analyst adds states.
- Prompts: the weekly prompt requires a regime state on every lesson; the
  daily and US prompts require the analyst to confirm today's state before
  citing a lesson, define RECOVERY, state the 0.25 ATR gap, and (daily) add
  TASK VALUE with the trap check and thesis-break condition.
- **Value**: `value.py` (screen, `fair_value`, `build_plan`, `rebalance_lines`),
  `lifecycle.py universe` (Sunday, whole India universe, 7-day cache,
  resumable; dossiers now carry `eps_ttm` and `op_cash_flow`), `value_verdict()`
  and `price_value_idea()` in `costs.py` (named `value` in `GATE_LABELS` and
  `gate_of`), the value card, the rebalance line and the weekly regime-state
  and value-book blocks in `send_telegram.py`. `section: "value"` is taxed as
  long-term equity and is outside the swing book, governor and stop caps.
- Config: `regime:` and `value:` blocks. Run scripts: `value.py` after the
  lifecycle build (daily, US); `lifecycle.py universe`, `value.py` and
  `lessons.py check` in the weekly run.
- Tests: 17 critical (plus one advisory), fixtures only. Docs updated:
  `how-it-works.md`, `reports.md`, `run-india.md`, `reference.md`.

## Not done, and why

- **NIFTY 50 P/E versus its own history** is omitted from the index-alternative
  line. A free source (niftyindices.com historical P/E) would need a scripted
  request with spoofed browser headers; I did not run that, so the card shows
  only the expense ratio (`value.index_fund_expense_pct`, a placeholder to
  verify against your fund).
- Value ideas are India-only (`value.include_us: false`); the Sunday build
  covers the India universe only.
- The 3/6/12-month NIFTY comparison per tranche only appears once those dates
  have passed; until then the book shows return since fill against NIFTY.
