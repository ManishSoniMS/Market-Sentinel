# v3.8 - patient entries (ruleset v2.6)

## The bug

Across 88 measured calls, 69.3% closed red on day one (chance ~50%), average
MAE -11.66%, 75% came within 75% of their stop. Entry zones sat at or above
the current price, so calls filled on the next print into strength that
mean-reverted. Thesis quality was not the cause.

## What changed

- `costs.py`: `patient_entry_verdict(idea, entry, atr_pct)`, called in
  `enrich()` after the geometry gate and before the stop-cap. Longs need
  `entry_hi <= price x (1 - x*ATR%/100)`; shorts need
  `entry_lo >= price x (1 + x*ATR%/100)`. Fails closed on missing ATR or
  price. Drops are prefixed `patient entry:` and named in the funnel
  (`GATE_LABELS`, `gate_of`).
- `config.yaml`: `geometry.patient_entry_enabled/_x_atr/_skip_invest`
  (true / 0.5 / false). `ruleset_version` v2.5 -> **v2.6** (selection changed).
- Both analyst prompts: PATIENT ENTRY rule with the 69.3% evidence, "unfilled
  is acceptable", negative `delta_to_entry_pct` expected.
- `attribution.py`: `entry_timing()` now returns `by_epoch` (calls_measured,
  pct_red_day1, avg_mae_pct, pct_within_75pct_of_stop per `ruleset_version`,
  NULL grouped as `pre-epoch`) plus an honest `verdict` (<20 calls = too small).
- `send_telegram.py`: weekly 🔬 block shows the per-epoch comparison; an empty
  v2.6 epoch renders as `n/a`, not a crash.
- 9 new critical tests (72 total).
- Docs: reference (config), reports (gate labels, epoch line), how-it-works,
  test counts 63 -> 72, HARDENING item 5 marked done with the baseline.

## Checked, not changed

- Tracker fill logic: longs fill at `entry_hi` when the day's low touches it,
  so a below-price zone fills on a pullback as intended.
- Expiry count is already reported weekly ("Expired untriggered").

## Deliberately NOT changed

`RUNAWAY_PCT`, `validity_days_*`, `max_hold_days`, `min_net_rr`, every
geometry threshold, tax engine, calendar, US slot gate; no confirmation bar.
One variable at a time, or the result is unattributable. If v2.6 day-one
redness stays high after 20+ calls, add the confirmation bar (HARDENING
option 2) as its own epoch.

## Known limits

`attribution.report()` returns early when no portfolio is registered, so
`entry_timing` is only written when a portfolio exists (pre-existing, not
changed). RUNAWAY_PCT is measured from `entry_hi`, which now sits lower, so a
runaway cancel triggers slightly further from price; left alone.
