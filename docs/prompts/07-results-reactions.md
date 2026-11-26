# Task 07 — Catch companies whose fresh results move the stock

Prerequisite: the rules in `CLAUDE.md` Part B (after task 05) or
`docs/prompts/00-context.md`.

---

## The problem

The owner noticed several companies rising strongly on a day when their
quarterly results had come out the day before, with positive numbers. The
reports did not mention them.

There are three possible reasons, and the fix depends on which:

1. **Never seen.** The screener ranks on price patterns. A stock that was
   quiet before its results does not make the shortlist of ~50, so the
   analyst never looks at it.
2. **Seen, then blocked by a rule.** The lessons file has a rule (L6 in
   recent reports) that says wait 5 sessions after a results announcement
   before entering. The India regime is BEARISH, which blocks new swing
   buys. The weekly report even said "best candidates are Q2 beats past
   their 5-session wait", so the system knew and chose to wait.
3. **Timing.** Many Indian companies announce during market hours or in the
   evening. At 07:15 the next morning the result is out but the price
   reaction has not happened yet, so the stock looks unremarkable.

**Step 0 is diagnosis.** The owner will list the tickers he noticed here:

```
TICKERS NOTICED: <fill in before running, e.g. ABC.NS, XYZ.NS>
DATE NOTICED:    <date>
```

For each one, check `out/shortlist.json`, the funnel history
(`data/funnel.jsonl`), the reports and logs for the days around the result,
and report which of the three reasons applied. If the logs for those days no
longer exist, say so. Fix all three regardless, but the summary must say
which one actually caused the miss.

## The design

There is a real, well-documented effect behind what the owner saw: after a
genuinely good result, a stock tends to keep drifting in that direction for
days to weeks, not just on day one. That is worth trading.

But buying the day-one jump is exactly what produced **69.3% of calls
closing red on day one**, which task 01 fixed with the patient-entry gate.
So the plan is: **spot every fresh result, explain it on day one, and buy
the pullback afterwards — not the jump.**

### 1. Results feed — `scripts/earnings.py` (new)

Python finds who reported and measures the reaction. Commands:
`earnings.py scan` (writes `out/earnings.json`) and `earnings.py show`.

**Who reported in the last `lookback_sessions` trading days**, across the
whole screening universe (not just the shortlist):

- India: NSE or BSE corporate announcements for the "Financial Results"
  category. Both block plain clients; use a browser `User-Agent` as the RSS
  feeds needed. Implement whichever works from this machine, test it, and
  report which one. As a second source, add Google News RSS queries such as
  `"Q2 results" when:1d` and match headlines to universe company names.
- US: `yfinance` earnings dates for the US universe, which also give the
  estimated and reported EPS and the surprise %. Record whether the release
  was before or after the US session.
- Tag every entry with its source. Use the union of sources; never let one
  failing source empty the list. If all sources fail, set
  `earnings_blind: true` (same idea as `news_blind`) and say so in the
  report.

**The reaction, computed by Python** from daily prices, for each reporter:

- the first trading session that could react (same day if announced before
  the open, otherwise the next session);
- gap at the open, and the reaction-day return, each in % **and in ATR
  units**;
- reaction-day return relative to its own index (NIFTY or S&P 500), so a
  rising market does not make everything look like a winner;
- volume on reaction day ÷ 20-day average volume;
- reaction-day low (this becomes the stop reference) and current price
  versus it;
- sessions elapsed since the reaction.

Also list companies **reporting in the next 5 sessions**, to feed the
existing earnings blackout and the week-ahead calendar.

### 2. The numbers in the result

The analyst reads the actual result (the exchange filing or the company's
press release, found by web search) for every reporter with a material
reaction, and writes into its report, with the source URL:

- revenue, operating profit (EBITDA or EBIT) and PAT for the quarter and the
  same quarter last year, with the unit as stated;
- whether profit growth came from operations or from one-offs (other
  income, tax write-back, exceptional gains);
- management guidance changes, if any.

**Python computes the growth percentages** from those values. The analyst
does not.

For companies that just reported, `lifecycle.py` must **bypass its 20-hour
cache** and rebuild the dossier, because the old one predates the result.

### 3. The report block — "📊 RESULTS JUST OUT"

Placed after the holdings section in the India report, and in the US report
for US names. One line per company that reported in the window and had
either a material reaction or a material change in numbers. Each line has:

`TICKER — Q2: revenue +X%, op. profit +Y%, PAT +Z% (from operations / one-off) · reacted +N% (+K ATR, vol M×, vs index +P%) · day D since result → STANCE`

Stances:

| Stance                 | Meaning                                                                                                                                                                                                     |
|------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 👀 **WATCH**           | Good result, reaction is happening or about to. Do **not** buy the jump; the system will look for a pullback entry. Shown on the morning after an evening result, so the owner is told about it on day one. |
| 🎯 **SETUP**           | A pullback entry exists now. A full idea card follows below with levels.                                                                                                                                    |
| ⚠️ **QUALITY CONCERN** | Headline profit up, but driven by one-offs or a revenue miss. Not a setup.                                                                                                                                  |
| 🔻 **NEGATIVE**        | Weak result. If the owner holds it, this also produces an exit review in the holdings section.                                                                                                              |
| —                      | Reported, nothing material.                                                                                                                                                                                 |

If the owner holds a company that reported, the holdings review must address
the result explicitly that morning. Never let a held company's results pass
without a line.

### 4. The trade setup — `post_earnings`

A new setup the analyst may publish, with these rules written into both
analyst prompts and enforced in code where they are mechanical:

- **Result quality:** revenue growth and operating-profit growth both
  positive year on year; profit growth not mainly from one-offs.
- **Real reaction:** reaction-day return relative to index ≥
  `min_reaction_atr` ATR, and volume ≥ `min_volume_multiple` × average.
- **No entry on reaction day.** Entry only in sessions
  `entry_window_sessions` (default 2 to 10) after the reaction.
- **Entry zone** must pass the existing patient-entry gate (below current
  price), which naturally means buying a pullback.
- **Stop** below the reaction-day low. If the stock falls back through the
  day it jumped from, the market has rejected the result and the idea is
  wrong. Must also satisfy the existing geometry gate (stop outside daily
  noise) and stop caps; if both cannot be satisfied, there is no trade.
- **Section** is `trade`. It may be `invest` only if the lifecycle dossier
  supports a long-term case on its own.
- At most `max_ideas_per_day` post-earnings ideas per run, inside the overall
  idea limit.

**Code gate** in `costs.py`: an idea tagged `setup: "post_earnings"` is
dropped unless `out/earnings.json` confirms the ticker reported in the
window, the reaction thresholds are met, today is inside the entry window,
and the stop is below the reaction-day low. Name it in the funnel
(`GATE_LABELS` and `gate_of()`), like every other gate.

**Two rules this setup conflicts with, resolved explicitly:**

- **Lesson L6 (wait 5 sessions after a result).** The new setup has its own
  timing rule (no entry on reaction day, entry window from session 2), which
  **replaces L6 for this setup only**. Write that into both analyst prompts.
  In `analyst_prompt_weekly.md`, tell the post-mortem to judge L6 against
  the `post_earnings` results once there are enough closed calls, rather
  than re-adding a blanket wait.
- **BEARISH regime.** A good result is a company-specific reason, but the
  regime gate exists for a reason too. Make it a config choice:
  `allow_in_bearish` (default `true`) with `bearish_alloc_multiplier`
  (default `0.5`), so post-earnings ideas in a falling market are allowed at
  half size. The regime of the stock's own market applies (India or US).

### 5. Measurement

The owner needs to know within weeks whether this works.

- Add a `setup` column to the calls table through the existing migration
  list. Values: `post_earnings` for this setup, `general` for everything
  else. Existing rows get `general`.
- The analyst writes `"setup"` on every idea; the tracker records it.
- `scorecard.py` and `attribution.py` report results **split by setup**:
  calls, hit rate, average R, day-one red %, average worst drawdown.
- The weekly review shows a `post_earnings` line once there is at least one
  closed call, with the usual "sample too small" wording below 20.

**Do not bump `ruleset_version`.** v2.6 is still collecting the sample that
tells us whether the patient-entry fix worked. A bump now would reset it.
The `setup` split measures the new setup separately without disturbing that.
Say this in the changelog.

### 6. Config

```yaml
earnings:
  enabled: true
  lookback_sessions: 3
  min_reaction_atr: 1.0        # reaction vs index, in ATR units
  min_volume_multiple: 2.0     # reaction-day volume vs 20-day average
  entry_window_sessions: [2, 10]
  allow_in_bearish: true
  bearish_alloc_multiplier: 0.5
  max_ideas_per_day: 1
```

### 7. Wiring

- `run_daily.sh` and `run_us.sh`: run `earnings.py scan` after the screener
  and **before** `lifecycle.py build`, so reporters get a fresh dossier.
  Failure logs a warning and continues; it must never block the run.
- Pass `out/earnings.json` to the analyst in both prompts' input lists.
- Add reporters with a material reaction to the analyst's view even if the
  screener did not shortlist them — this is the fix for reason 1.

## Tests

Fixtures only (synthetic price series and a synthetic `earnings.json` in a
temp directory). Critical tier:

1. `earnings_reaction_day_is_next_session_for_evening_results` — a result
   announced after the close reacts on the next trading day; one announced
   before the open reacts the same day. Uses the NSE/US calendars, so a
   holiday is skipped.
2. `earnings_reaction_measured_against_index` — stock +5%, index +4% → the
   relative reaction is +1%, not +5%.
3. `earnings_reaction_in_atr_units`.
4. `earnings_volume_multiple`.
5. `post_earnings_gate_rejects_reaction_day_entry` — session 1 → dropped.
6. `post_earnings_gate_accepts_pullback_in_window` — session 3, zone below
   price, stop below reaction low → passes.
7. `post_earnings_gate_rejects_stop_above_reaction_low`.
8. `post_earnings_gate_rejects_unconfirmed_reporter` — ticker not in
   `earnings.json` → dropped.
9. `post_earnings_gate_appears_in_the_funnel`.
10. `post_earnings_bearish_alloc_is_halved` — and `allow_in_bearish: false`
    drops it.
11. `earnings_growth_computed_by_python` — quarter vs same quarter last year,
    with unit conversion; the analyst's own % is ignored.
12. `earnings_one_off_profit_is_quality_concern` — PAT up 40% while
    operating profit falls → `QUALITY CONCERN`, never `SETUP`.
13. `earnings_failure_sets_blind_flag_not_crash`.
14. `lifecycle_cache_bypassed_for_fresh_reporters`.
15. `calls_setup_column_defaults_to_general` — migration on an old fixture
    database leaves existing rows as `general`.
16. `scorecard_splits_by_setup`.
17. `prompts_state_the_l6_override_and_no_chase_rule` — both analyst prompts
    contain the "replaces L6 for this setup only" and "no entry on reaction
    day" rules, so prompts and gate cannot drift.

## Do not do these

- Do not let the analyst recommend buying on the reaction day.
- Do not loosen the patient-entry, geometry or stop-cap gates to make these
  ideas fit.
- Do not delete lesson L6 from `data/lessons.md`; scope it.
- Do not bump `ruleset_version`.
- Do not add a paid data source.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/earnings.py scan && python3 scripts/earnings.py show
bash scripts/run_daily.sh --force
bash scripts/run_us.sh --force
```

Report: which India results source worked, how many reporters it found for
the last 3 sessions, whether the tickers the owner noticed appear in
`earnings.json` and with what stance, and the Step 0 diagnosis for each.

## Deliver

Full implementation, tests and output, changelog (explain why no epoch
bump), and doc updates per the `CLAUDE.md` impact map — `docs/reports.md`
(new block and stances), `docs/how-it-works.md` (new setup, gate, data
flow), `docs/run-india.md` and `docs/run-us.md` (new step), `docs/reference.md`
(script, commands, config).