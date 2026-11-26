# Task 01 — Fix entry timing (patient entries)

Prerequisite: read `docs/prompts/00-context.md` first and obey every
invariant in it.

---

## The problem, with evidence

Across 88 measured calls:

| Measure | Value | Baseline |
|---|---|---|
| Closed red on **day one** | **69.3%** | ~50% = chance |
| Average maximum adverse excursion | **−11.66%** | — |
| Came within 75% of their stop | **75%** | — |

A coin flip would do better on day one. This is **not** thesis quality — it
is entries triggering into strength that immediately mean-reverts. The
analyst places entry zones at or above the current price, the call fills
instantly on the next print, and the position is underwater before the thesis
has had a chance to be right or wrong.

`scripts/attribution.py` already computes `day1_pct` and `mae_pct` per call,
so the measurement side exists. Read `entry_timing()` there before starting.

## The fix

Two mechanical changes plus the measurement needed to tell whether they
worked.

### 1. A patient-entry gate in `costs.py`

For a **long**, require the **top** of the entry zone to sit meaningfully
**below** the current price:

```
entry_hi  <=  current_price × (1 − patient_entry_x_atr × atr_pct / 100)
```

For a **short** (`section == "short"` or `action in ("SELL", "SHORT")`),
mirror it — the **bottom** of the zone must sit above the current price:

```
entry_lo  >=  current_price × (1 + patient_entry_x_atr × atr_pct / 100)
```

Rules:

- Default `patient_entry_x_atr: 0.5`. On a 2% ATR stock that is a 1% pullback.
- **Fail closed** when `atr_pct` is missing or `current_price` is missing or
  non-positive — consistent with `geometry_verdict`, which returns
  `"volatility unknown — levels cannot be verified"`.
- Skip the gate entirely for `section == "invest"` **only if**
  `patient_entry_skip_invest: true` in config. Default it to `false` — the
  data does not distinguish invest from trade on day-one redness, so
  defaulting to exempting invest ideas would be an assumption, not a finding.
  Make the flag exist so it can be tested cheaply later.
- Honour `patient_entry_enabled: true|false` so the whole gate can be
  switched off without editing code.
- Return `""` when sound, else a reason string in the house style, e.g.
  `"entry 101.0 not below price 100.5 by 0.5x ATR (needs <= 99.5)"`.

Place it as a new function `patient_entry_verdict(idea, entry, atr_pct)`
next to `geometry_verdict`, and call it in `enrich()` immediately **after**
the geometry gate and **before** the stop-cap check. Use the same
`dropped.append(...)` pattern so the funnel picks it up.

### 2. Funnel attribution

A gate that drops ideas without naming itself is unacceptable:

- Add `"patient_entry": "entry not patient enough (chasing strength)"` to
  `GATE_LABELS`.
- Add a `if "patient entry:" in r: return "patient_entry"` branch to
  `gate_of()`, and prefix your drop reasons with `patient entry:` so it
  matches, exactly as the geometry gate does with `geometry:`.

### 3. Config

Add to `config.yaml` under `geometry:`, with comments explaining the 69.3%
figure that motivated it:

```yaml
  patient_entry_enabled: true
  patient_entry_x_atr: 0.5        # zone must sit this many ATRs below price
  patient_entry_skip_invest: false
```

### 4. Prompt changes — both India and US

In `scripts/analyst_prompt_daily.md` and `scripts/analyst_prompt_us.md`, add
an entry-placement rule to the QUALITY RULES / geometry section. It must:

- State that for a BUY the entry zone must sit **below** the current price by
  at least `0.5 × atr_pct`, and that code enforces this.
- Explain **why**, with the number: 69.3% of past calls closed red on day
  one, so buying the current print has been systematically wrong.
- Say explicitly that an unfilled idea is an **acceptable outcome** — the
  analyst must not widen the zone upward to guarantee a fill. Expiring
  unfilled is cheaper than filling badly.
- Tell it that `delta_to_entry_pct` will therefore normally be **negative**
  for longs, and that a positive value is a signal the zone is wrong.
- Mirror the rule for shorts.

Keep the wording in the existing voice of those files and do not disturb
surrounding rules.

### 5. Epoch bump

Set `ruleset_version: "v2.6"` in `config.yaml`.

This change **does** alter which ideas get published, so the scorecard must
segment it. (Contrast: v3.5 deliberately did *not* bump, because it changed
arithmetic rather than selection. Read the policy in `00-context.md`.)

### 6. Measurement — the acceptance criterion

Hit rate is far too slow a signal; it needs months. The fast signal is
day-one redness, which is already computed.

In `scripts/attribution.py`:

- Make `entry_timing()` additionally report the same statistics **split by
  `ruleset_version`**. That column already exists on the `calls` table
  (confirmed — see the schema in `tracker.py`), so no migration is needed.
  Older rows may have it NULL; group those under `"pre-epoch"` rather than
  dropping them.
- Report, per epoch: `calls_measured`, `pct_red_day1`, `avg_mae_pct`,
  `pct_within_75pct_of_stop`.
- Add a `verdict` string that is honest about sample size: below 20 measured
  calls in the new epoch it must say the sample is too small to conclude
  anything, not report a percentage as if it were meaningful.

In `scripts/send_telegram.py`, surface this in the weekly 🔬 block as a
before/after comparison, e.g.:

```
🔬 Entry timing — v2.5: 69.3% red day one (88 calls)
                 v2.6: 41.2% red day one (17 calls) — sample still small
```

### 7. The expected cost, which must be visible

This gate will reduce the number of filled calls. More calls will stay
PENDING and then EXPIRE untriggered. **That is the intended trade-off**, not
a regression — but it must be measurable rather than silent:

- Confirm the funnel and the weekly scorecard already report expiry counts.
  If the expiry rate is not visible in the weekly report, add it.
- Do **not** compensate by loosening `validity_days` or the runaway
  cancellation (`RUNAWAY_PCT = 4.0` in `tracker.py`). Changing two variables
  at once makes the result unattributable.

Read `tracker.py`'s fill logic first: longs fill at `entry_hi` when the day's
low touches the zone, so a below-price zone genuinely changes fill behaviour.
Verify your gate does not break that.

## Tests — all critical unless noted

Add to `tests/run_tests.py`, named so the regression is obvious:

1. `costs_patient_entry_rejects_chasing_strength` — a long with
   `entry_zone = [100, 101]` at `current_price = 100.5`, ATR 2%, is rejected.
2. `costs_patient_entry_accepts_a_pullback_zone` — the same idea with
   `entry_zone = [98, 99]` passes.
3. `costs_patient_entry_mirrors_for_shorts` — a short must be rejected when
   its zone sits *below* price and accepted when above.
4. `costs_patient_entry_fails_closed_on_unknown_volatility` — no ATR, or no
   `current_price`, returns a rejection reason.
5. `costs_patient_entry_respects_the_disable_flag` — with
   `patient_entry_enabled` false, the chasing idea passes.
6. `costs_patient_entry_appears_in_the_funnel` — `gate_of()` maps a patient
   entry reason to `"patient_entry"` and `GATE_LABELS` has that key. (This is
   the test that stops the gate dropping ideas anonymously.)
7. `prompts_state_the_patient_entry_rule` — both prompt files mention the
   rule and the 69.3% evidence, so prompt and code cannot drift apart.
8. `attribution_splits_entry_timing_by_epoch` — the per-epoch structure
   exists and a small sample produces the "too small to conclude" verdict
   rather than a bare percentage.
9. `config_carries_the_patient_entry_settings` — the three keys exist and
   `patient_entry_x_atr` is inside a sane range (0 < x <= 3).

Keep every one of these in the **critical** tier: they depend only on code
and config, which is exactly what the meta-test permits.

## Do not do these

- Do not change `RUNAWAY_PCT`, `validity_days_*`, `max_hold_days`,
  `min_net_rr`, or any geometry threshold. One variable at a time.
- Do not add a "confirmation bar" (requiring a second day's hold) in this
  task. It is a reasonable alternative, listed in `HARDENING.md` as option 2,
  but implementing both at once makes the result unattributable. If you think
  it is better, say so in your summary and leave it unimplemented.
- Do not touch the tax engine, the calendar, or the US slot gate.
- Do not loosen any existing gate to offset the drop in published ideas.

## Verify

```bash
python3 tests/run_tests.py                 # expect 72/72 (63 + 9), all green
bash scripts/run_daily.sh --force
bash scripts/run_us.sh --force
```

On the live runs, check and report:

- how many ideas the patient-entry gate dropped, and whether the funnel names
  it correctly in the Telegram message;
- that surviving ideas show a **negative** `delta_to_entry_pct` for longs;
- that the weekly 🔬 block renders the epoch comparison without crashing on
  an empty v2.6 sample.

## Deliver

Per `00-context.md`: full implementation, the nine tests, pasted test output,
a `CHANGELOG-v3.8.md` entry, updated docs where this makes them wrong
(`docs/how-it-works.md` gate list, `docs/reference.md` config section,
`docs/reports.md` funnel labels, and the HARDENING.md item 5 marked done),
and a clear statement of anything you could not verify.

Also update `HARDENING.md`: move entry timing out of "Still open" and record
what the baseline was, so the next person can tell whether it worked.