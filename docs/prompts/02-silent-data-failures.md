# Task 02 — Two silent data failures, both fail-open

Prerequisite: read `docs/prompts/00-context.md` first and obey every
invariant in it. The relevant one here is **"Fail closed on unknowns"**.

Evidence: the weekly review for w/e 2026-10-19.

---

## Bug A — holdings get no lifecycle dossier (priority order starves them)

### What the report showed

The Sunday deep dive ran on **ADANIENSOL.NS, 28.6% of the owner's
portfolio**, and said:

> "lifecycle.json carries **NO entry** for this holding, so figures are from
> filings/press."
> "lifecycle has no utilities median… Valuation vs its own history: **not
> available**."

Valuation against an asset's own history is the single most useful output of
the lifecycle module, and it was missing for the largest position in the
book, two days before that company's Q2 results.

### Root cause (already diagnosed — verify, then fix)

In `scripts/lifecycle.py`:

```python
def targets() -> list[str]:
    t: list[str] = []
    for fn in ("shortlist.json", "portfolio.json", "open_calls.json"):
        ...
def build(limit: int = 40) -> dict:
    tickers = targets()[:limit]
```

`shortlist.json` is scanned **first**, and it holds ~50 tickers (the screener
merges top-N trade and top-N invest for each market: 30 India + 20 US). After
dedupe the first 40 slots are therefore **all screener candidates**, and
holdings plus open calls are truncated away entirely.

So the module dossiers names the owner might buy, while starving the names
where his money already is. Confirm this by running
`python3 scripts/lifecycle.py build` and checking whether any
`portfolio.json` ticker appears in `out/lifecycle.json`.

### The fix

1. **Reverse the priority order.** Real money first:
   `portfolio.json` → `open_calls.json` → `shortlist.json`. Positions the
   owner holds and calls already published outrank candidates.
2. **Never truncate the money.** Holdings and open calls must be dossiered
   in full, however many there are. Apply `limit` only to the remaining
   shortlist budget — e.g. keep all must-have tickers, then fill up to
   `limit` with shortlist names, and raise the default `limit` to 60 since
   most are served from the ~20h cache anyway.
3. **Make a coverage gap loud.** After building, compare the dossier keys
   against `portfolio.json` positions. For any holding with no dossier,
   print a `[lifecycle] WARN: no dossier for holding <TICKER> (<reason>)`
   line and record them in the output JSON as `uncovered_holdings` with the
   reason — truncated, fetch failed, or classified as having no fundamentals.
4. **Surface it where it is read.** Add `uncovered_holdings` to the analyst
   prompts' description of `out/lifecycle.json` so the analyst knows the
   difference between "this asset has no fundamentals" and "we failed to
   fetch them", and must say which in `data_gap`.
5. Make the sector-median threshold visible rather than silent: when a
   sector has fewer than the required number of priced names, say so in the
   asset's entry (e.g. `"sector_pe_median": null, "sector_pe_note": "only 2
   priced names in Utilities — median needs 3"`) so the analyst does not
   report "not available" with no explanation.

Do **not** change the cache TTL, the durability scoring, or the dossier
contents in this task.

---

## Bug B — an unknown ETF premium does not block anything (fail-open)

### What the report showed

```
🏷 India-listed global ETF premiums vs NAV:
❓ MON100.NS: UNKNOWN — could not match NAV; check manually
❓ MAFANG.NS: UNKNOWN — could not match NAV; check manually
❓ MASPTOP50.NS: UNKNOWN — could not match NAV; check manually
```

**All three.** And the modelled route cost quietly carried a guessed
`₹647 premium risk` figure instead of a measured one.

### Why this is the dangerous one

This is the protection against the single largest loss mechanism in the whole
international module. SEBI's overseas cap has been full since 2022, so these
ETFs trade **above** the value of what they hold — commonly 15–20%, one
reported at 235%. Buying at +18% means losing about 15% when it normalises,
even if the Nasdaq rises.

In `scripts/intl.py`, `max_acceptable_premium_pct` is only consulted **inside
the branch where a premium could be computed**. When the NAV cannot be
matched, the row gets a soft advisory verdict and **nothing stops the idea**.
The only other protection is a sentence in the analyst prompts, which says
"never recommend one above the configured premium cap" — unenforceable when
the cap cannot be evaluated, and with no rule at all for the unknown case.

This is the same shape as the geometry gate that once failed open on a
missing ATR. The invariant is already written down; this code violates it.

### Diagnose before fixing

All three failing at once points at the **fetch**, not the name matching —
if `fetch_amfi_navs()` returns an empty dict every lookup misses. Determine
which it is and report it:

```bash
python3 scripts/intl.py premium          # read the [intl] AMFI: N lines
```

- If `N` is 0 or the fetch printed a failure: the problem is the HTTP call.
  Add a browser `User-Agent` if absent, a retry, and a clear distinction in
  the output between `nav_source: "amfi"`, `nav_source: "fetch_failed"` and
  `nav_source: "name_unmatched"`. The phone runs on a mobile network and
  AMFI has blocked default clients before — this project already hit exactly
  that with RSS feeds.
- If `N` is in the thousands, the fault is name matching. Make it robust:
  case-fold, strip punctuation and whitespace, drop plan suffixes such as
  "- Growth"/"- Direct Plan", and match on a normalised form before falling
  back to a substring search. Print the two closest near-misses per failed
  ticker so a stale `nav_name` in `config.yaml` is obvious.

Report which cause it actually was. Do not fix both blindly.

### The fail-closed gate

A prompt instruction is not a gate. Add a real one in `scripts/costs.py`,
along`geometry_verdict`:

```python
def intl_etf_premium_verdict(idea) -> str:
    """'' if safe to publish, else the reason to drop it."""
```

Rules:

- Applies to any idea whose ticker is in `intl.etf_watchlist` (read the list
  from `config.yaml`; do not hard-code tickers).
- Read the live figure from `out/intl.json`.
- **Premium above `max_acceptable_premium_pct` → drop.**
- **Premium unknown or `out/intl.json` missing → drop.** Reason must name the
  cause, e.g. `"intl premium: unknown (NAV unmatched) — cannot verify NAV
  premium, refusing to publish"`.
- Honour a config flag `intl.block_unknown_premium: true` so the behaviour is
  switchable, defaulting to `true`.
- Call it in `enrich()` after the geometry gate, with the same
  `dropped.append(...)` pattern.
- Add `"intl_premium": "ETF premium unverified or above cap"` to
  `GATE_LABELS`, and an `if "intl premium:" in r: return "intl_premium"`
  branch in `gate_of()`, so the funnel names it.

Also add one line to both analyst prompts: if `out/intl.json` reports a
premium as UNKNOWN for a ticker, treat that ticker as **unavailable today**
and say so in `rejected_candidates` with stage `other`. The prompt and the
gate must agree.

---

## Tests — critical tier, code and config only

Add to `tests/run_tests.py`:

1. `lifecycle_dossiers_holdings_before_candidates` — build `targets()` with a
   50-ticker shortlist and a 5-position portfolio; every holding must appear,
   and holdings must precede shortlist names. **This is the regression test
   for the ADANIENSOL gap** — name it so that is obvious from the failure.
2. `lifecycle_limit_never_truncates_real_money` — with `limit` set below the
   number of holdings, all holdings still survive.
3. `lifecycle_reports_uncovered_holdings` — a holding whose dossier fails
   appears in `uncovered_holdings` with a reason, and a WARN is printed.
4. `costs_unknown_etf_premium_blocks_publication` — a watchlist ETF idea with
   no premium data in `out/intl.json` is dropped, and the reason says the
   premium could not be verified.
5. `costs_high_etf_premium_blocks_publication` — premium above the cap is
   dropped.
6. `costs_normal_etf_premium_passes` — premium inside the cap passes.
7. `costs_premium_gate_ignores_non_watchlist_tickers` — an ordinary Indian
   equity is unaffected.
8. `costs_premium_gate_appears_in_the_funnel` — `gate_of()` maps the reason
   and `GATE_LABELS` carries the key.
9. `costs_premium_gate_respects_its_flag` — with
   `intl.block_unknown_premium` false, the unknown case passes.
10. `prompts_cover_unknown_etf_premium` — both prompt files instruct the
    analyst to treat an UNKNOWN premium as unavailable, so prompt and gate
    cannot drift.

Build fixtures in a temp directory; do not read the real `out/` or `data/`.

---

## Do not do these

- **Do not bump `ruleset_version`.** Neither fix changes the *selection
  rules* for ordinary ideas — Bug A is data coverage and Bug B closes a gate
  that should never have been open. v2.6 has only just started accumulating a
  sample; resetting it now would measure nothing. (See the epoch policy in
  `00-context.md`.)
- Do not touch the patient-entry gate, the tax engine, the calendars, or the
  scorecard.
- Do not "solve" the unknown premium by widening `max_acceptable_premium_pct`.
- Do not add a new dependency to parse AMFI's file — it is plain text.

---

## Verify

```bash
python3 tests/run_tests.py          # expect 72 + 10 = 82, all green
python3 scripts/intl.py premium     # report the AMFI line and the cause
python3 scripts/lifecycle.py build
python3 scripts/lifecycle.py show
bash scripts/run_daily.sh --force
```

In your summary, state plainly:

1. Which AMFI failure it was — fetch or name matching — with the evidence.
2. Whether ADANIENSOL.NS now has a dossier, and whether
   `valuation.vs_own_history` is populated for it. If it is still missing,
   say why rather than reporting the task as done.
3. The `uncovered_holdings` list after a real build.
4. How many ideas the new premium gate dropped on the live run (likely zero —
   say so rather than implying it was exercised).

## Deliver

Per `00-context.md`: full implementation, the ten tests, pasted test output,
a `CHANGELOG-v3.9.md` entry, and updated docs —
`docs/international.md` (the premium section now describes a real gate),
`docs/how-it-works.md` (gate list), `docs/reference.md` (new config keys),
`docs/reports.md` (new funnel label). All internal links must still resolve.

Say explicitly what you could not verify.