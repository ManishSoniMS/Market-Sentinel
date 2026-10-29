# v3.14 — catch companies whose fresh results move the stock

**Problem fixed:** stocks rose strongly the day after good quarterly results
and the reports never mentioned them. Three causes, all addressed: the
screener ranks price patterns so a quiet-before-results stock never reached
the shortlist; lesson L6 (wait 5 sessions after a result) and the BEARISH
regime blocked the ones that did; and an evening result has not moved the
price at 07:15.

## Changed
- `scripts/earnings.py` (new): `scan` unions NSE corporate announcements
  (browser User-Agent only), Google News headlines matched to universe names
  and the Nasdaq earnings calendar; every entry is tagged with its sources.
  For each reporter Python picks the first session that could react (same day
  before the open, otherwise the next, holidays skipped), then measures gap
  and return in % and ATR units, return relative to NIFTY / S&P 500, volume
  against the 20-day average, the reaction-day low and sessions since. Also
  lists reporters due in the next 5 sessions. `earnings_blind` (per market)
  is set when every source for a market fails; `scan` can never raise.
- `earnings.py enrich` (after `costs.py enrich`): growth % computed from the
  analyst's raw quarter and year-ago values (units converted, the analyst's
  own percentages ignored), stance (WATCH / SETUP / QUALITY CONCERN /
  NEGATIVE / —), a line for every held reporter the analyst skipped, and a
  REVIEW row in holdings for a held company with a weak result.
- `costs.py`: `post_earnings` gate (named in `GATE_LABELS` / `gate_of`):
  confirmed reporter, real reaction (>= `min_reaction_atr` ATR vs index on
  >= `min_volume_multiple` x volume), never on the reaction day, entry window
  sessions 2-10, stop below the reaction-day low, revenue and operating profit
  both up without mainly one-off profit, at most `max_ideas_per_day`. In a
  BEARISH market for the stock's own regime the allocation is x0.5 (or the
  idea is dropped when `allow_in_bearish` is false). Geometry, patient-entry
  and stop caps are untouched. Every idea now carries `setup`.
- `tracker.py`: `setup` column via the migration list; old rows are `general`.
  `scorecard.py` (`by_setup`: calls, hit rate, average R) and
  `attribution.py` (`by_setup`: day-one red %, average worst drawdown).
  The weekly review shows a post-earnings line once there is a closed call
  and says "sample too small" below 20.
- `lifecycle.py`: reporters in the window bypass the 20-hour cache; material
  reporters are added to its targets ahead of the shortlist.
- Telegram: "RESULTS JUST OUT" block after holdings (India and US).
- Prompts: `out/earnings.json` input, TASK RESULTS, the post_earnings rules
  ("no entry on the reaction day"; "replaces L6 for this setup only"),
  `results` array and `setup` field. The weekly prompt keeps L6 and tells the
  post-mortem to judge it against post_earnings results (>= 20 closed calls)
  instead of re-adding a blanket wait. L6 in `data/lessons.md` is scoped, not
  deleted.
- `run_daily.sh` / `run_us.sh`: scan after the screener and before the
  lifecycle build; enrich after costs. Failures only warn.
- Config: `earnings:` block. Tests: 17 critical, fixtures only.

## Why `ruleset_version` is NOT bumped
v2.6 is still collecting the sample that tells us whether the patient-entry
fix worked; a bump would reset it. The `setup` split measures the new setup
on its own without disturbing that sample.

## Deliberately not changed
- Patient-entry, geometry and stop-cap gates; no paid data source.

## Not verified
- No `run_daily.sh --force` / `run_us.sh --force` (they message Telegram and
  spend Pro quota). Run for real: `earnings.py scan`/`show`, the gate and the
  results block on a real reporter (with illustrative result numbers).
- A live analyst has not yet written `results` or `setup`.
- BSE refuses scripts. NSE session-cookie priming was NOT attempted (judged
  bot-check circumvention); the plain-User-Agent endpoint works.
- Step 0 diagnosis needs the tickers the owner noticed (the prompt file's
  placeholder was never filled in).

## Second bug noticed, not fixed
- `send_telegram.py` daily GATE table has no `patient_entry` label, so that
  gate shows its raw name in "WHY NO IDEAS TODAY".
