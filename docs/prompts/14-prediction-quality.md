# Task 14 — Fix what is distorting the predictions

Prerequisite: `CLAUDE.md` Part B rules. Independent of tasks 12–13; can run
before or after them.

---

## Evidence (from `state/calls.sql` as of 2026-12-08)

| Period                       | Calls | Closed | Won      | Average per call |
|------------------------------|-------|--------|----------|------------------|
| Jul–Aug, old rules           | 85    | 82     | 36 (44%) | −0.06%           |
| v2.5 + v2.6                  | 9     | 6      | 0        | −7.9%            |
| v2.7 (current, since 26 Nov) | **0** | —      | —        | —                |
| US calls, all time           | —     | 12     | 4 (33%)  | **−4.5%**        |

No ordinary call has been published since 19 November, while
`market_context.json` on 8 December rated India **BULLISH**. Four value ideas
were published (in `value_tranches`, not `calls`):

| Ticker | Price | Fair value (mid) | Implied upside |
|---|---|---|---|
| APLAPOLLO.NS | 1,472 | 2,044 | +39% |
| LUPIN.NS | 2,016 | 4,535 | **+125%** |
| KPIL.NS | 1,324 | 2,203 | +66% |
| NATIONALUM.NS | 305 | 742 | **+144%** |

## Step 0 — Why nothing was published since 19 November

Read `data/funnel.jsonl` for every run since 2026-11-19 and produce a table:
date, market, regime, screened, considered, proposed, published, top analyst
rejection stages, top gate drops (with counts). Also read the last few
`out/run_*.log` files that still exist. State plainly **which stage or gate
removed the most ideas**, with numbers. Put the table in the changelog.
Fixes below come second to what this table shows: if it reveals a blocker not
listed here, report it and fix it in the same spirit (named, tested, no
silent loosening).

## Fix 1 — Fair values are inflated (a bug)

`value.py fair_value()` = latest EPS × the company's own 5-year median P/E
(low) and × the sector median P/E (high). Two errors push it up:

1. **Depressed-year P/Es inflate the median.** In a year when profit
   collapsed, P/E is huge. Lupin had weak profit years recently; those years
   pull its 5-year median P/E up, and multiplying by today's recovered EPS
   overstates value.
2. **Cyclicals at peak earnings.** NALCO's earnings follow aluminium prices.
   Trailing EPS near a cycle peak × a median P/E taken from trough years
   produces a fair value far above anything the stock has traded at.

Confirm both from `out/lifecycle.json` for LUPIN.NS and NATIONALUM.NS (show
the yearly EPS, year-end prices and P/Es) before changing anything.

Then:

- **Clean the P/E history**: when computing `pe_own_median_5y` in
  `lifecycle.py`, exclude years whose EPS was below
  `value.min_eps_ratio_for_pe` (default 0.6) of the latest full-year EPS,
  and require at least 3 remaining years. Otherwise `None`, and the name
  cannot get a fair value.
- **Normalise EPS for cyclicals**: for sectors listed in
  `value.cyclical_sectors` (default: Basic Materials, Energy, plus metals and
  mining industries), use the **average EPS of the available years** instead
  of trailing EPS. Mark the card `cyclical — normalised EPS`.
- **Sanity cap**: if the after-tax upside exceeds
  `value.max_plausible_upside_pct` (default 60), the idea is not published as
  a value idea. It goes to the 🗳 YOUR CALL section (task 08), reason
  `fair value likely distorted (+X%)`.
- Re-run the screen on the four published names and report old vs new fair
  values. If any of them would no longer pass, say so plainly in the
  changelog **and** add one line to the next weekly report under the value
  book: `Fair-value method corrected on <date>: <ticker> no longer meets the
  value test (was +X%, now +Y%). Review before adding tranches.` Existing
  tranches stay tracked; nothing is deleted.

## Fix 2 — Value ideas are invisible to the scorecard

The weekly health line ("v2.7: 0 calls, too early to judge") ignores the
value book entirely. Add the value book to the scorecard as its own line
(number of names, tranches filled, return vs NIFTY since each fill) and to
the funnel's published count, labelled as value. Store the NIFTY close at the
time of each tranche fill (`nifty_at_fill` is currently left empty at
publication and looked up later); fill it at fill time.

## Fix 3 — Losses that genuinely save tax should count

The net reward-to-risk calculation charges tax on a winning trade but gives
no credit on a losing one. That is correct when the owner has no gains to set
the loss against, and too pessimistic when he does. `plan.py` already knows
the year's realised gains. Change `costs.net_numbers()` so that a loss is
reduced by the tax it would actually save: a short-term loss × the
short-term rate, **only up to** the gains this financial year that could
absorb it (short-term loss offsets short-term then long-term gains; respect
the Sec 112A allowance already applied). Crypto losses save nothing
(115BBH).

Note: the owner's realised gains this year are currently about zero, so this
will change nothing **today**. It will matter once he books gains. That is
the right behaviour. Do not credit tax that would not actually be saved.

## Fix 4 — Short trades can't work in calm markets; offer a longer swing

With the current 21-day window, a trade's target can be at most about 3.9×
the stock's daily range, and its stop must be at least 1.8×. After about
0.9% costs and 20.8% tax on the gain, any stock with a daily range
below roughly 1.9% cannot reach the 1.2 minimum reward-to-risk. In calm,
rising markets most large companies move 1–1.5% a day, so the trade section
switches itself off exactly when the market is going up.

Don't loosen the reward-to-risk rule. Instead, compute in **shadow mode**
what a longer swing window would do:

- Add `max_hold_days.trade_long` (default 40, still under the 2-month limit
  for a "trade", still short-term tax) and a matching geometry window.
- For every candidate the pre-gate or the geometry gate dropped since
  2026-11-19 (Step 0 data), compute whether it would have been feasible at 40
  days. Report the count.
- **Do not switch it on.** Leave the live window at 21 and report the shadow
  result. Enabling it changes selection and needs the owner's decision and an
  epoch bump.

## Fix 5 — The US swing record, in shadow mode

US calls: 12 closed, 33% won, −4.5% per call, against roughly 2% FX cost per
round trip. Add `us.sections_allowed` (default: all current sections,
unchanged) and report in the weekly review, under the US line: US closed
calls by section, hit rate and average return. If after 20 closed US
**trade** calls the average stays negative, the weekly review must
recommend restricting US to invest and value, citing the numbers. Do not
change the default yourself.

## Fix 6 — Near-misses are not being recorded

Task 08 tracks 🗳 YOUR CALL ideas as paper calls with `tier="near_miss"`.
The ledger has **zero** such rows. Find out whether no run produced
near-misses (check the funnel and reports) or whether logging is broken. If
broken, fix and test. If none were produced, report that.

## Epoch

Fixes 1, 2, 3 and 6 do not change which ordinary calls get published under
today's conditions (Fix 1 affects value ideas, which are tracked
separately). Do **not** bump `ruleset_version`. Fixes 4 and 5 are shadow
only.

## Tests (critical tier, fixtures only)

1. `pe_history_excludes_depressed_eps_years`
2. `cyclical_sectors_use_normalised_eps`
3. `implausible_value_upside_goes_to_your_call`
4. `value_book_counts_in_scorecard_and_funnel`
5. `nifty_at_fill_is_recorded_at_fill_time`
6. `loss_tax_credit_only_up_to_absorbable_gains`
7. `loss_tax_credit_zero_when_no_gains_and_for_crypto`
8. `shadow_trade_long_window_never_changes_live_selection`
9. `us_section_breakdown_in_weekly`
10. `near_misses_are_logged_with_tier` (or a test proving the cause found)

## Do not do these

- Do not lower `min_net_rr`, `min_net_target_pct`, `min_durability` or
  `min_upside_pct`.
- Do not delete or rewrite existing value tranches or calls.
- Do not enable the 40-day window or restrict US sections.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/value.py
bash scripts/run_daily.sh --force
bash scripts/run_weekly.sh
```

Report: the Step 0 table and the main blocker, old vs new fair values for the
four value names, the shadow count for the 40-day window, the near-miss
finding, and anything you could not verify.

## Deliver

Full implementation, tests and output, changelog, and doc updates per the
`CLAUDE.md` impact map: `docs/how-it-works.md` (fair-value method, tax
credit), `docs/reports.md` (value book in scorecard, US breakdown),
`docs/reference.md` (new config keys).