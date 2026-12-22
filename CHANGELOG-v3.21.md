# v3.21 — NSE's MCP servers, chart analysis (SCMP stopped)

**Epoch: unchanged (`v2.8`).** No live gate, regime or threshold changed; the
chart checks and the breadth regime are shadow only. `ruleset_version` is not
bumped. **From 2026-12-21 the analyst sees an NSE line (India run) and CHART
lines (both runs) in its brief**, so scorecards comparing calls before and
after that date compare different context.

## Step 0: terms checks
- **NSE MCP: passed.** `nseindia.in/nse-mcp` offers the servers to "third party
  applications and AI systems ... for informational purpose only and not ...
  any commercial purposes" and forbids training on the data. Personal
  end-of-day research fits. `mcp.nseindia.in/robots.txt` answers 302 to the
  HTML page: no rules. Quotes in `docs/sources.md`. The full NSE Terms of
  Use page timed out and was **not** read.
- **SCMP: failed, Part C not built.** Terms 3.2.1 prohibit any automated
  system accessing SCMP Content "for any purpose" and RAG/AI use. robots.txt
  does not disallow `/rss`, but the terms control. `www.scmp.com` is listed
  under `scrape.not_allowed` with that reason, and a test pins that no SCMP
  feed is in `news_feeds_world`. The china-channel keyword additions were not
  made either (they were tied to the SCMP headlines).

## What changed
- `scripts/nse_mcp.py`: MCP client (initialize with session id, JSON and SSE
  replies, cursor paging, per-day cache, call cap, 403/429 stop, one 5xx
  retry). `mcp.nseindia.in` added to `scrape.allowed_domains`; NSE website
  entries untouched. User agent now 3.21.
- `scripts/nse_context.py`, called from `official.run()` (India run, no new
  cron step): official closes into `close_mismatches()`; corporate actions
  into dossiers; breadth, NIFTY valuation and mood into
  `market_context.json` `nse` and one brief line; own history file with a
  percentile only from 60 days; candidate history cross-check.
- `tracker.py`: `call_adjustments` table; a split or bonus rescales an open
  call once, keyed on `(call_id, ex_date)`; dividends are not scaled (flagged
  at 1% of price in the dossier). `chart_shadow` table and nullable
  `calls.chart_setup` (migrated with ALTER TABLE).
- `scripts/chart.py`: ATR, trend, swing levels, breakout, squeeze, RSI
  divergence, volume balance, relative strength, 52-week position and setup
  label; `out/charts.json`; CHART lines in the brief; plan images after the
  report (skipped without matplotlib).
- `scripts/shadow_review.py` and the weekly SHADOW CHECKS block; the shadow
  breadth regime is logged in `data/funnel.jsonl` beside the live regime.
- Both analyst prompts: levels must come from the CHART lines; a target beyond
  a 3-touch level is called out.
- Run scripts: a chart stage before the pre-gate and a best-effort image step
  after Telegram.

## Found on the real servers
- 25 + 18 tools across the two servers. Mapped: breadth, index snapshot,
  index valuation, market mood, bulk quote, corporate actions, stock history,
  volume analysis. **No FII/DII tool and no delivery data**
  (`deliveryQty` is always 0), so flows stay unavailable and delivery is not in
  dossiers.
- First live run flagged 0.6-0.7% "mismatches" on bars three months back:
  Yahoo's history is dividend-adjusted, NSE's is raw. The history check now
  compares the newest 5 sessions only (test
  `history_check_ignores_old_dividend_adjusted_days`).
- `get_index_valuation` also returns NSE's own percentile over its stated
  window; it is kept apart as `nse_pe_percentile`, while our own percentile
  waits for 60 days as specified.

## Measured (one real India official stage, cold cache)
- 23 MCP calls, 3 cache hits; about 36 s wall time (the 1 s gap per request
  dominates). That is over the 30 s budget on a cold cache; a same-day rerun
  made 12 calls. Reduce `max_calls_per_run` or the candidate count to cut it.
- Close mismatches on the first run: 0. Corporate actions hitting open
  calls: none in the window.
- `scripts/ab_check.sh` was **not** run (it downloads prices three times); no
  before/after figure is claimed.

## Tests
Critical tests added for the MCP client (session, JSON/SSE, errors, 403 stop,
cache and cap), the allowlist, missing mapping, close mismatches, split and
dividend handling, the 60-day percentile, the shadow regime, chart features,
setup order, shadow-only checks, short history, missing matplotlib, the SCMP
refusal and the absent FII/DII tool. Advisory: `nse_mcp_live_tools_list`
(`MS_LIVE=1`).

## Could not build or verify
- Part C (SCMP) by design; see Step 0.
- FII/DII and delivery data: not offered by NSE's servers.
- `bash scripts/run_daily.sh --force`, `run_us.sh --force`, `run_weekly.sh`
  and `ab_check.sh` were not run: they call the analyst, send real Telegram
  messages and download prices repeatedly. Stages I changed were run
  individually: `official.py run`, `chart.py run`, `brief.build`.
- Chart images: matplotlib is not installed here, so rendering was only
  tested for the skip path.
- A real split/bonus on an open call has not happened; rescaling is tested on
  a recorded HDFCBANK bonus fixture only.
- The breadth regime and percentiles show `n/a` until history accumulates
  (1 day recorded).
- The new stage's added wall time on the phone is unmeasured.
