# v3.20 — What was distorting the predictions

**Epoch: unchanged (`v2.8`).** Fixes 1, 2, 3 and 6 do not change which
ordinary calls get published today: Fix 1 changes value ideas, which are a
separate book; the tax credit in Fix 3 is zero while realised gains are zero.
Fixes 4 and 5 are shadow reports. `ruleset_version` is not bumped.

## Step 0 — why no ordinary call was published after 19 November

From `data/funnel.jsonl` (India runs; this machine has no US run logs after
3 November, see "Could not verify"):

| Date       | Market | Regime  | Screened | Pre-gate drops | Considered | Proposed | Published | Analyst rejections by stage                            | Code-gate drops |
|------------|--------|---------|----------|----------------|------------|----------|-----------|--------------------------------------------------------|-----------------|
| 2026-11-19 | India  | BULLISH | 48       | 0              | 7          | 2        | 1         | theme_cap 2, news 1, lesson 1, other 1                 | post_earnings 1 |
| 2026-11-23 | India  | BULLISH | 49       | 0              | 5          | 0        | 0         | lesson 2, news 2, catalyst 1                           | none            |
| 2026-11-24 | India  | BULLISH | 49       | 0              | 3          | 0        | 0         | other 3                                                | none            |
| 2026-11-25 | India  | BULLISH | 50       | 0              | 5          | 0        | 0         | lesson 2, valuation 2, news 1                          | none            |
| 2026-11-26 | India  | BULLISH | 50       | 0              | 6          | 1        | 1 (value) | lesson 2, geometry 1, valuation 1, other 1             | none            |
| 2026-11-27 | India  | BULLISH | 29       | 0              | 5          | 0        | 0         | lesson 2, valuation 2, news 1                          | none            |
| 2026-11-30 | India  | BULLISH | 50       | 0              | 7          | 2        | 2 (value) | lesson 3, news 1, other 1                              | none            |
| 2026-12-01 | India  | BULLISH | 30       | 0              | 5          | 0        | 0         | lesson 2, news 1, valuation 1, other 1                 | none            |
| 2026-12-02 | India  | BULLISH | 29       | 0              | 5          | 0        | 0         | lesson 2, valuation 2, news 1                          | none            |
| 2026-12-03 | India  | BULLISH | 29       | 0              | 6          | 1        | 1 (value) | lesson 1, geometry 1, catalyst 1, theme_cap 1, other 1 | none            |
| 2026-12-07 | India  | BULLISH | 49       | 0              | 6          | 1        | 1 (value) | valuation 2, geometry 1, lesson 1, other 1             | none            |
| 2026-12-08 | India  | BULLISH | 28       | 0              | 6          | 1        | 1 (value) | valuation 2, lesson 2, other 1                         | none            |
| 2026-12-09 | India  | BULLISH | 29       | 0              | 6          | 1        | 1 (value) | valuation 2, other 1, catalyst 1, lesson 1             | none            |
| 2026-12-10 | India  | BULLISH | 29       | 0              | 5          | 0        | 0         | valuation 2, other 1, catalyst 1, lesson 1             | none            |

Totals for the 13 runs after 19 November: analyst rejections `lesson` 21,
`valuation` 16, `other` 11, `news` 7, `catalyst` 4, `geometry` 3,
`theme_cap` 1. **Code gates removed nothing** (the pre-gate dropped 0 every
day; no geometry, stop-cap or net R:R drop). Every "published" in that period
was a value idea.

**The main blocker is the analyst's judgement, chiefly lesson L1** ("require
a named, dated catalyst before opening"): 21 of 63 rejections cite a lesson,
and the run logs quote L1 by name on 23 and 25 November, 9 and 10 December
("Lesson L1 requires a dated event before buying, so there are no swing or
invest ideas"). L2 (wait for the RBI decision, then for India CPI on
14 December) held back rate-sensitive names from 30 November to 3 December.
`valuation` (16) is the second. None of the task's suspected code blockers
(the 21-day geometry window, the loss-side tax) removed an idea in this
period. Not fixed here: L1 is the analyst's lesson, learned from 36 cases,
and loosening it is not a code change. It is the thing to look at first.

Two side observations: the analyst considers only 5 to 7 of about 29 to 50
screened names a day and lists at most five rejections, so most of the
shortlist is never named in the funnel. And on 7 and 8 December the funnel
says "1 published" but `value_tranches` has no row for those dates: a value
idea for a name already in the book is published again and not logged
(one live staged buy per name). Reported, not changed.

## Fix 1 — fair values were inflated (a bug)

Confirmed from fresh dossiers before changing anything (EPS = net income /
current shares; price = close on the fiscal year end):

| Name          | FY   | EPS    | Price  | P/E                                                |
|---------------|------|--------|--------|----------------------------------------------------|
| LUPIN.NS      | FY23 | 9.40   | 634    | 67.4                                               |
|               | FY24 | 41.86  | 1,588  | 37.9                                               |
|               | FY25 | 71.75  | 2,001  | 27.9                                               |
|               | FY26 | 116.60 | 2,297  | 19.7                                               |
|               |      |        | median | **32.9** (× trailing EPS 113.5 = Rs 3,733 low end) |
| NATIONALUM.NS | FY23 | 7.81   | 68     | 8.7                                                |
|               | FY24 | 10.83  | 137    | 12.6                                               |
|               | FY25 | 28.68  | 165    | 5.8                                                |
|               | FY26 | 31.56  | 378    | 12.0                                               |
|               |      |        | median | 10.3                                               |

Lupin is the depressed-year case: two collapsed-profit years pull the
median to 32.9 against a normal ~20 to 28. NALCO's own median (10.3) is not
inflated; its +144% came from peak trailing EPS (38.7) times the high end of
the range, the Basic Materials sector median P/E of about 28.

- `lifecycle.clean_pe_history()`: years with EPS below
  `value.min_eps_ratio_for_pe` (0.6) of the latest full year are left out of
  `pe_own_median_5y`; fewer than `value.min_pe_years` (3) left means no
  median and no fair value. Each dossier keeps `present.pe_history` (year,
  EPS, price, P/E, used or why not) and a `pe_method` marker.
- Cyclicals (`value.cyclical_sectors`: Basic Materials, Energy; or an
  industry matching `value.cyclical_industry_words`) use
  `present.eps_normalised`, the average EPS of the years on file. The value
  card says `cyclical — normalised EPS`.
- `value.max_plausible_upside_pct` (60): above it, `costs.value_verdict()`
  sends the idea to YOUR CALL as `fair value likely distorted (+X%)`.
- A dossier cached before this change has no `pe_method`: `fair_value()`
  refuses it (new named rule `pe_history_stale`), and the daily build and
  the Sunday universe build treat it as expired and refetch it.

Old against new, from freshly built dossiers on 2026-12-11:

| Name          | Published           | Old fair mid | Old after-tax upside | New                                                                                          |
|---------------|---------------------|--------------|----------------------|----------------------------------------------------------------------------------------------|
| APLAPOLLO.NS  | 2026-11-26 at 1,472 | 2,044        | +34%                 | cyclical, normalised EPS 30.0: fair 850 to 1,666, mid 1,258, **−22%**: fails the upside rule |
| LUPIN.NS      | 2026-11-30 at 2,016 | 4,535        | +109%                | FY23 and FY24 left out, 2 years remain: **no fair value**                                    |
| KPIL.NS       | 2026-11-30 at 1,324 | 2,203        | +58%                 | FY23 to FY25 below 0.6x FY26: **no fair value**                                              |
| NATIONALUM.NS | 2026-12-03 at 305   | 742          | +125%                | FY23 and FY24 left out: **no fair value**                                                    |
| BLS.NS        | 2026-12-09 at 230   | 627          | +150%                | FY23 and FY24 left out: **no fair value**                                                    |

**None of the five value names passes the corrected test.** Their tranches
stay tracked; nothing is deleted. The weekly review in the 14 days after
2026-12-11 carries one line per name under the value book: `Fair-value
method corrected on 2026-12-11: <ticker> no longer meets the value test (was
+X%, now +Y%). Review before adding tranches.`

The value screen passes 0 of 508 names until the Sunday universe build
refetches them. Rebuilding the 24 names that passed under the old method
gives 12 that pass the new method and the cap (ITC, CAPLIPOINT, KPITTECH,
TCS, WIPRO, RITES, EMAMILTD, IEX, DABUR, RRKABEL, CCL, ECLERX), 3 sent to
YOUR CALL by the cap (SCI +280%, CHAMBLFERT +90%, INDUSTOWER +71%), and the
rest failing. Note: the 0.6 rule removes fast growers such as KPIL whose
earlier years were small; that is the specified behaviour.

## Fix 2 — the value book counts

- `scorecard.value_summary()`: names, tranches filled and pending, average
  return since fill against NIFTY. The weekly shows it under the health
  verdict.
- The funnel records `published_value` and `published_calls`; the weekly
  says `N published (V of them value ideas)`.
- `nifty_at_fill` is stored when a tranche fills, including the tranche
  filled at publication (`tracker.nifty_now()`). Existing rows are left as
  they are; `value_book()` still looks the level up for them.

## Fix 3 — losses that really save tax

`costs.loss_tax_credit_pct()` is the year's tax with and without the loss at
the stop (`plan.tax_on()` over `plan.realised_this_fy()`), so set-off order
and the Sec 112A allowance are the Act's. `net_numbers()` takes the realised
buckets, reduces `net_loss_at_stop_pct` by the credit and reports
`loss_tax_credit_pct`; net R:R divides by the risk less the credit
(`costs.net_rr()`). Zero for crypto (115BBH), intraday shorts and an
unreadable book. The owner's realised gains this year are about zero, so
nothing changes today.

## Fix 4 — longer trade window, shadow only

`max_hold_days.trade_long: 40`. `pregate.trade_feasible()` asks whether any
trade setup could pass at 21 and at 40 days; the counts go into
`out/pre_gate.json`, each day's funnel line and the weekly. Live selection
does not read them.

**Shadow result.** Since 19 November the pre-gate and the geometry gate
dropped **0** candidates, so the task's count (dropped names that 40 days
would rescue) is 0. On today's India shortlist a trade could work for 27 of
29 names at 21 days and 27 at 40. The best-case 21-day threshold is a daily
range of about 1.05% (0.70% at 40 days), not 1.9%, and the screener's India
shortlist runs from 2.3% to 4.9%. The two names that fail are too volatile
for the 8% stop cap. The 21-day window is not what kept ideas out.

## Fix 5 — the US record by section, shadow only

`us.sections_allowed` (default `[trade, invest, value, short]`; a US idea
outside it is dropped under the named gate `us_section`) and
`us.min_closed_trade_calls_to_judge` (20). The weekly shows US closed calls by
section and recommends `[invest, value]` once 20 US trade calls have closed
with a negative average.

On the ledger today: **11 closed US invest calls, 36.4% won, −4.81% average;
0 closed US trade calls.** The −4.5% US record is invest, not swing trades,
so the trade-based recommendation cannot fire on today's data. The twelfth
call in the task's count is a BTC crypto call priced in USD; crypto is now
kept out of the US breakdown.

## Fix 6 — near-misses

Cause found: **none were produced.** Near-miss logging arrived on
2026-11-26; since then code gates dropped nothing (table above), and the
analyst's own rejections are not near-misses. The swing path logs correctly
(`near_miss` tier, tracked 0). A real bug was next to it: a **value**
near-miss has no stop and `log_near_misses()` skipped it silently. Fix 1
creates exactly those, so they are now paper rows in `value_tranches` with
`setup = 'near_miss'`, kept out of the value book, the committed-rupees total
and the one-buy-per-name check.

## Tests

Critical: `pe_history_excludes_depressed_eps_years`,
`cyclical_sectors_use_normalised_eps`,
`implausible_value_upside_goes_to_your_call`,
`value_book_counts_in_scorecard_and_funnel`,
`nifty_at_fill_is_recorded_at_fill_time`,
`loss_tax_credit_only_up_to_absorbable_gains`,
`loss_tax_credit_zero_when_no_gains_and_for_crypto`,
`shadow_trade_long_window_never_changes_live_selection`,
`us_section_breakdown_in_weekly`, `near_misses_are_logged_with_tier`.
`value_screen_applies_every_threshold` covers the new `pe_history_stale` rule.

## Not changed

`min_net_rr`, `min_net_target_pct`, `min_durability` and `min_upside_pct` are
untouched. No tranche or call was deleted or rewritten. The 40-day window is
not on, and `us.sections_allowed` still lists every section.
