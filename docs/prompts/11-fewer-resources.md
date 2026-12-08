# Task 11 — Use fewer resources without losing output

Prerequisite: `CLAUDE.md` Part B rules. Best done after tasks 08–10, so it
optimises the final pipeline.

---

## The rule for this task

**Measure first, change second, prove no loss third.** Every optimisation
here must come with a before/after number and evidence that the output did
not get worse. "It should be faster" is not evidence.

The two costs that matter:

1. **Claude Pro usage**: two headless analyst runs a weekday plus Sunday,
   each with `--max-turns` 35–40 and many WebSearch/Read turns.
2. **Phone time and data**: the screener downloads one year of daily prices
   for ~900 tickers, the morning and evening runs both do it, and it takes
   5–10 minutes on the phone.

## Step 0 — Usage logging (do this before anything else)

Add `scripts/usage.py` and wire it into all three run scripts:

- **Per stage**: wall time, success, and for network stages the number of
  requests and bytes (wrap the screener's and lifecycle's download calls).
- **Per Claude call**: run the analyst with `--output-format json` and record
  turns, token usage, duration and the cost/usage fields the installed CLI
  version returns. **Check the actual field names on this machine** (run one
  call and inspect the JSON) instead of assuming them. The run scripts
  currently check `out/report.json` for success; keep that check working —
  the JSON output goes to stdout, the report still goes to the file.
- Append one line per run to `out/usage.jsonl`; `usage.py show` prints the
  last 10 runs and averages; the weekly review gets one line:
  `⚙️ Last 5 runs: avg 7m40s, 41 Claude turns, ~X tokens`.

Then record a **baseline**: two forced India runs and two forced US runs on
the current code. Keep the numbers; the summary must compare against them.

## The optimisations, in order of expected payoff

Do them in this order, re-measuring after each. Stop and report if one makes
the output worse.

### 1. Don't screen the US in the morning

Since the US has its own evening run, the morning India run no longer needs
US prices for ideas. Check every consumer of `shortlist.json["us"]` in the
India path (the analyst prompt, holdings review of US holdings, risk). If US
holdings need a price, fetch just those tickers. Add `screener.markets:
[india]` for the morning and `[us]` for the evening (CLI flag
`--markets`). This roughly halves the morning screen.

### 2. A local price cache

`data/prices.db` (SQLite, standard library), table
`ohlcv(ticker, date, open, high, low, close, volume)`:

- first run backfills one year; later runs fetch only from the last cached
  date (`start=` instead of `period="1y"`), in the existing chunks;
- **adjusted prices change after splits and dividends.** For each ticker,
  compare the newly fetched overlap day with the cached close; if they differ
  by more than 0.5%, refetch that ticker's full year. Also refetch any ticker
  whose cache is older than 30 days;
- regenerable: gitignored, never synced, safe to delete (the next run
  backfills);
- screener, lifecycle, risk, earnings (task 07), terminal (task 10) all read
  from it through one function.

**Correctness proof:** for 20 random tickers, compare cache-derived
indicators (RSI, ATR%, 50DMA, scores) with a fresh full download. Max
difference must be below 0.1% on closes and must not change any shortlist
membership. Paste the comparison.

### 3. Pre-gate before Claude

The analyst currently researches candidates that the code gates are certain
to drop afterwards. For each shortlist candidate, Python can tell in advance
whether **any** setup could pass: given its ATR, the hold window, the
patient-entry and stop rules, and the cost at the planned ticket (task 08),
is the largest reachable net target ≥ `min_net_target_pct` with net R:R ≥
`min_net_rr`? If not, no level the analyst chooses can pass.

- Drop those before the analyst sees them, record them in the funnel as a
  new named stage `pre_gate` ("no setup could pass the gates at this
  volatility"), and add it to `GATE_LABELS`/`gate_of()`.
- Never pre-gate holdings, value candidates (task 09) or fresh-results names
  (task 07); they are judged on other grounds.
- Report how many candidates this removes per run.

### 4. One compact brief for the analyst

Python assembles `out/analyst_brief.json` with only the fields the prompts
use: regimes, the trimmed candidate list (top fields only, not every
indicator), holdings with their dossier summary and flags, open calls,
results and value candidates, IPO facts, active lessons. The prompts tell the
analyst to read the brief first and open the full files only when a field it
needs is missing. Keep every original file; they are the debugging record.

### 5. Share research between runs

Have the analyst write a short per-ticker research note to
`out/research_cache/<TICKER>.json` (`{as_of, summary, key_facts, sources}`),
and tell it in all prompts to reuse a note under `research_cache_hours`
(default 18) old and search only for news after its `as_of`. The evening US
run and the next morning then stop repeating the same searches. Python
deletes notes older than 3 days.

### 6. Cheaper model for mechanical extraction only

The main judgement calls (India, US, weekly) stay on the configured best
model. The extraction sub-steps — reading RHP pages into facts (task 06),
pulling results figures (task 07) — can run as separate, short headless calls
on `models.extraction` (config). This is safe because Python verifies those
outputs (quote check, unit check, consistency checks) and marks failures
unverified. If extraction is currently inside the main call, split it out
only if the measured saving is real.

### 7. A lite run for genuinely quiet days

If, after the pre-gate, there are no viable candidates, no value candidates,
no holding with news, results or an alert, and no live IPO: run the analyst
with a holdings-only instruction and `--max-turns 12`, or skip Claude and
send a Python-only report saying exactly that. Config `lite_mode: true`.
**A report is always sent.** The report must say "lite run — nothing needed
full research today" so it is never mistaken for a full one.

### 8. Right-size `--max-turns` and caches

- Set each run's `--max-turns` to the measured 90th percentile plus 25%,
  from `usage.jsonl`, instead of a guessed 35–40. Record the numbers.
- Lifecycle cache TTL by kind: holdings 20h; other candidates 7 days unless
  they just reported (task 07 bypass already exists).

## Proving no loss of output

LLM runs differ even on identical code, so split the proof:

- **Deterministic parts must match exactly** (or within the stated
  tolerance): screener scores and shortlist, regimes, lifecycle values,
  pre-gate decisions, all Python arithmetic. Add `scripts/ab_check.sh`, which
  runs the old pipeline (previous commit, in a separate git worktree and
  `out/` directory) and the new one with `--force` on the same day and
  compares these files. Paste the result.
- **Analyst output** is compared qualitatively for the A/B day (same holdings
  verdicts? same or explained difference in published ideas?), then tracked
  for a week: published ideas per day, near-misses, and holdings coverage
  must not fall. Add these three to the weekly ⚙️ line.

## Tests (critical tier, fixtures only)

1. `price_cache_fetches_only_missing_days` (mocked downloader)
2. `price_cache_refetches_on_adjustment_mismatch`
3. `price_cache_indicators_match_full_download` (fixture series)
4. `screener_markets_flag_limits_download`
5. `pre_gate_drops_only_impossible_candidates` — a candidate that can pass at
   some level is kept
6. `pre_gate_never_touches_holdings_value_or_results_names`
7. `pre_gate_appears_in_the_funnel`
8. `analyst_brief_contains_every_field_the_prompts_name` — parse the prompts
   for the brief's field names and check each exists
9. `research_cache_expires_and_is_pruned`
10. `lite_mode_still_sends_a_report_and_says_so`
11. `usage_logger_parses_cli_json` (fixture captured from the real CLI)
12. `run_scripts_still_detect_report_success_with_json_output`

## Do not do these

- Do not reduce `max_ideas`, the holdings review, the news sources, or the
  model used for the main analysis.
- Do not cache anything that is synced; caches are local and regenerable.
- Do not keep an optimisation whose A/B check shows a difference you cannot
  explain.

## Verify and report

```bash
python3 tests/run_tests.py
python3 scripts/usage.py show
bash scripts/ab_check.sh
```

The summary must contain a before/after table per run type: wall time,
network data, Claude turns, tokens, and the output measures (candidates
researched, ideas published, holdings covered). Plus anything you could not
measure on the phone itself.

## Deliver

Full implementation, tests and output, changelog with the before/after
table, and doc updates per the `CLAUDE.md` impact map: `docs/how-it-works.md`
(price cache, pre-gate, brief, lite run), `docs/operations.md` (`usage.py`,
`ab_check.sh`, deleting caches), `docs/reference.md`, `docs/run-india.md` and
`docs/run-us.md` (stage changes).