# v3.9 - two silent data failures, both fail-open

`ruleset_version` is **not** bumped (stays v2.6): neither fix changes the
selection rules for ordinary ideas. Bug A is data coverage; Bug B closes a gate
that should never have been open. Resetting the young v2.6 sample would
measure nothing.

## Bug A - holdings got no lifecycle dossier

`lifecycle.targets()` scanned `shortlist.json` (~50 names) first and `build()`
kept `[:40]`, so every holding and open call was truncated away. The Sunday
review of ADANIENSOL.NS (28.6% of the book) had no dossier and no valuation
against its own history.

- `lifecycle.py`: priority is now holdings -> open calls -> shortlist.
  `select(limit)` never truncates holdings/open calls; `limit` (default raised
  40 -> 60) only budgets shortlist names.
- `uncovered_holdings` in `out/lifecycle.json` (reason: fetch failed /
  truncated / no fundamentals) plus a loud
  `[lifecycle] WARN: no dossier for holding <T> (<reason>)`.
- A null `sector_pe_median` now carries `sector_pe_note` ("only N priced names
  in <sector> - median needs 3").
- Both prompts describe `uncovered_holdings` and `sector_pe_note`.

## Bug B - an unknown ETF premium blocked nothing

- **Cause: parser, not fetch and not name matching.** AMFI's NAVAll.txt has 8
  columns (`code;ISIN;ISIN;name;plan;option;NAV;date`); `fetch_amfi_navs` read
  NAV from column 4 (the empty plan field for ETFs). HTTP was 200 / 1.5 MB, but
  every `float()` failed, so `AMFI: 0 scheme NAVs loaded` and all three ETFs
  were UNKNOWN. NAV is now the second-to-last field.
- `intl.py`: retry x3 with the browser User-Agent; `nav_source` per row
  (`amfi` / `fetch_failed` / `name_unmatched`); normalised name matching
  (case, punctuation) with exact-then-shortest-containing, so the ETF is never
  confused with its "Fund of Fund" sibling; near-misses printed for a stale
  `nav_name`.
- `costs.py`: `intl_etf_premium_verdict(idea)`, called in `enrich()` after the
  patient-entry gate. Watchlist ETF with premium above
  `max_acceptable_premium_pct`, unknown premium, or missing `out/intl.json`
  -> dropped (`intl premium:`), named in the funnel (`intl_premium`).
  `intl.block_unknown_premium: true` is the switch.
- Both prompts: UNKNOWN premium = ticker unavailable today, report in
  `rejected_candidates` stage `other`.

Real premiums once measurable (2026-10-19): MON100 +15.3%, MAFANG +57.8%,
MASPTOP50 +55.9%. All three are now blocked, which is the point.

## Tests

11 new critical tests (83 total): ten from the task plus
`intl_parses_amfi_eight_column_rows_and_matches_names`, which pins the actual
root cause. All use temp-dir fixtures.

## Deliberately not changed

`max_acceptable_premium_pct`, cache TTL, durability scoring, dossier contents,
patient-entry gate, tax, calendar, scorecard, `ruleset_version`.
