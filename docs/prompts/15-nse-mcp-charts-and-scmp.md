# Task 15 — Official NSE data through NSE's MCP server, chart analysis, SCMP headlines

Prerequisite: `CLAUDE.md` Part B rules. Builds on tasks 12–14 (price store,
`fetch.py` allowlist, `official.py`, world news in `news.py`). Version: v3.21.

Run it as: `read CLAUDE.md, then docs/prompts/15-nse-mcp-charts-and-scmp.md, then do the task`.

---

## What was checked before writing this (2026-12-21)

**NSE MCP.** NSE runs its own MCP server (page: https://www.nseindia.com/nse-mcp,
which redirects to `www.nseindia.in/nse-mcp`).
- It has two remote endpoints, and neither needs a key or registration:
  `https://mcp.nseindia.in/bhavcopy/cm/mcp` and `https://mcp.nseindia.in/cmmkt/mcp`.
- The page names these tools: `get_stock_history` (OHLCV, max 3 months per
  call), `get_ltp_by_date`, `get_bulk_quote` (up to 50 symbols),
  `get_market_breadth`, `get_top_movers`, `get_top_by_volume`,
  `compare_stocks`, `moving_average`, `get_52_week_high_low`,
  `get_volume_analysis`, `get_corporate_actions`, `search_symbols`,
  `nse_lookup_symbol`, `compare_indices`, `get_index_history`,
  `get_index_movers`, `get_index_performance`, `get_index_snapshot`,
  `get_index_valuation`, `get_market_mood`, `get_stock_vs_index`. It claims
  "35+" tools in all. It does not say which server holds which tool.
- Data: 5 years of end-of-day history for 3,500+ equities. Intraday quotes
  run 1–3 minutes behind. There is no order book.
- Terms as summarised on the page: for information and learning only; not
  for commercial use, real-time trading or investment-advice products; no
  licence to train AI on the data; NSE's Terms of Use apply. The page says
  the MCP is for "third party applications and AI systems".
- Why this matters: `config.yaml` → `scrape.not_allowed` blocks
  `www.nseindia.com` and `nsearchives.nseindia.com`, because NSE's website
  terms forbid automated collection. So the `fii_dii`, `bulk_deals`,
  `block_deals`, `bhavcopy`, `results` and `shareholding` sources in
  `official.py` are all "not fetched". The last `market_context.json`
  (2026-12-19) shows `flows.available: false`. The MCP endpoint is the
  channel NSE publishes for programs, and it is a different host.

**SCMP.**
- Public RSS feeds exist at `https://www.scmp.com/rss/<id>/feed`. Each feed
  has about 50 items with title, a truncated excerpt, link, pubDate and
  author. They carry no copyright element.
- Articles are paywalled. Third-party scraper vendors warn that republishing
  article text is not permitted.
- SCMP's terms page (`https://www.scmp.com/terms-conditions`) and its
  robots.txt were **not** readable from the planning session. You must read
  them (Step 0).

**Repo facts.**
- `news.py` → `feed_urls()` already reads `news_feeds_world.publishers` (BBC,
  CNBC, NYT and others) as plain RSS. It keeps only title, source, link and
  timestamp, clusters the headlines and caps them at `news_max_clusters`.
- `prices.py` keeps full OHLCV in `data/prices.db`, while
  `out/price_cache.json` holds close and volume only.
- `terminal.py` already has `levels()` and `render_chart()` for `/gp`, with
  matplotlib optional.

## Verdict this task implements

1. **NSE MCP: yes, from Python.**
    - `scripts/nse_mcp.py` talks to the remote server over HTTPS with
      `requests`. That means no Node, no new dependency, and it runs on the
      phone.
    - Python fetches, checks and stores the numbers. Claude sees the results
      in the brief, as it does every other number.
    - The headless analyst does **not** get MCP tools in this task: numbers
      must come from Python, and tool results inflate tokens.
2. **Chart analysis: yes, computed in Python** from `data/prices.db` and
   written to `out/charts.json`. Claude interprets labels, never draws levels
   itself. New chart checks run in **shadow** only.
3. **SCMP: headlines only, through its public RSS feeds**, in the existing
   world-news path. Do not fetch articles, get around the paywall, use
   headless browsers or Scrapling's stealth modes, or store excerpts.

---

## Step 0 — Terms checks (stop if either fails)

1. WebFetch NSE's Terms of Use (linked from the MCP page) and the MCP page
   itself. Quote the clauses on MCP or automated access, personal use,
   commercial use and caching into `docs/sources.md`; create that file if it
   is missing, add it to the docs index and the `docs/reference.md` file map.
    - Personal, non-commercial research that reads end-of-day data once or
      twice a day fits "informational". If the terms forbid any automated
      client use outside an AI chat app, **stop**: report the clause and build
      nothing for Part A.
2. WebFetch `https://www.scmp.com/terms-conditions` and
   `https://www.scmp.com/robots.txt`. Quote what they say about RSS, robots,
   automated access and personal use into `docs/sources.md`.
    - If robots.txt disallows `/rss` for all agents, or the terms forbid
      automated reading of the feeds, **stop Part C** and report. Everything
      else still ships.
3. Check `https://mcp.nseindia.in/robots.txt` through the existing
   `fetch.policy`/robots path.
    - A 404 counts as no rules. If it disallows the MCP paths, stop Part A.

## Step 1 — Discover the real tools (do not guess names or shapes)

Write `scripts/nse_mcp.py` (Part A1) first, then run:

```bash
python3 scripts/nse_mcp.py tools        # both servers: names, descriptions, input schemas
python3 scripts/nse_mcp.py call bhavcopy get_market_breadth '{}'
```

- `tools` writes `out/nse_mcp_tools.json`. Read it.
- Record one trimmed real response for every tool you use in
  `tests/fixtures/nse_mcp/<tool>.json`. Tests parse these fixtures, never
  the network.
- Check whether any tool on either server returns FII/DII flows, delivery
  quantity or percentage, or index PE/PB history. Write down what exists.
- Parts A2 and A3 depend on what you find. Where a tool does not exist,
  skip that feature and list it under "could not build".

---

## Part A — NSE MCP

### A1. `scripts/nse_mcp.py`: a minimal MCP client (streamable HTTP, JSON-RPC 2.0)

- **Requests.** POST JSON to the endpoint with headers
  `Content-Type: application/json` and
  `Accept: application/json, text/event-stream`, plus `User-Agent` from
  `scrape.user_agent` (bump it to 3.21).
- **Handshake.**
    - Send `initialize` with `protocolVersion: "2025-06-18"`,
      `capabilities: {}` and `clientInfo: {name: "MarketSentinel", version: "3.21"}`.
    - If the server answers with another version, use that one. If it rejects
      the version and names the ones it supports, retry once with the newest of
      those.
    - Keep the `Mcp-Session-Id` response header and send it on every later
      request.
    - Then send `notifications/initialized`, which has no id and expects no
      result.
- **Responses** come either as JSON or as SSE (`text/event-stream`). For
  SSE, parse the `data:` lines and take the JSON-RPC message whose `id`
  matches. Ignore server notifications.
- **`tools/list`.** Follow `nextCursor` pages.
- **`tools/call`.** Send `{name, arguments}`.
    - Prefer `structuredContent`. Otherwise use `content[]` items of type
      `text`, parsed as JSON when they are JSON.
    - `isError: true` or a JSON-RPC `error` raises `McpError` with the message.
- **Politeness.**
    - One request at a time, spaced by the allowlist entry's `gap_s`.
    - Timeout comes from `scrape.timeout_s`.
    - A 403 or 429 stops all MCP calls for the rest of the run and is recorded
      for health. Never get around it.
    - A 5xx gets one retry, then the call fails.
    - Cap calls per run at `nse_mcp.max_calls_per_run`.
- **Cache.** Each day's results go under the existing fetch cache directory,
  keyed by server + tool + sorted-args hash. A second run on the same day
  reuses them. The `--fresh` flag skips the cache.
- **Allowlist.** Add `mcp.nseindia.in` to `scrape.allowed_domains` with
  `gap_s: 1` and a `why` that quotes the MCP page's purpose and links
  `docs/sources.md`. Leave `www.nseindia.com` and the other `not_allowed`
  entries exactly as they are.
- **Session handling.** The client builds its session through the same
  injectable pattern as `fetch.Fetcher`, so tests pass a fake.
- **CLI.** `tools`, `call SERVER TOOL JSON`, and `status` (reachable or not,
  calls used, cache hits).

Config, documented in `docs/reference.md`:

```yaml
nse_mcp:
  enabled: true
  servers:
    bhavcopy: "https://mcp.nseindia.in/bhavcopy/cm/mcp"
    cmmkt:    "https://mcp.nseindia.in/cmmkt/mcp"
  max_calls_per_run: 25
  tools: {}      # need -> {server, tool, args}; fill from Step 1, e.g.
                 # breadth: {server: bhavcopy, tool: get_market_breadth, args: {}}
  history_file: "data/nse_history.jsonl"   # own daily log, for percentiles
```

`tools:` maps *our* needs to *their* tool names. Each need is a key; a
missing key means that feature is off and the brief says so in one line.
The needs: `breadth`, `index_snapshot`, `index_valuation`, `market_mood`,
`bulk_quote`, `corporate_actions`, `stock_history`, `volume_analysis` and,
if it exists, `fii_dii`.

### A2. What the pipeline uses it for

Add a stage that calls `nse_mcp` from `official.py`; do not make a new cron
step. Find the right place in `run_daily.sh` by reading it: after the price
store refresh and before the brief. The India run only.

1. **Official close check (brings back a check that is off today).**
    - `bulk_quote` fetches previous-day exchange closes for holdings, open
      calls and the shortlist, at most 50 per call.
    - Feed them to the existing `close_mismatches()`.
    - A mismatch above `official.close_diff_pct` follows the handling that
      already exists for that function. Read it and do not invent new
      handling.
2. **Corporate actions (correctness fix).**
    - Fetch actions for the next 30 days and the last 5 days, for holdings,
      open calls and candidates.
    - Put them in each dossier: type, ex-date, ratio or amount.
    - In `tracker.py`, when a **split or bonus** ex-date passes for an open
      call, scale its entry band, stop and target by the ratio. Log a line,
      and record the original values in a new `adjustments` column or
      side-table. Yahoo's adjusted prices would otherwise show a fake stop
      hit.
    - Dividends are not scaled. A dividend of 1% or more of price inside a
      candidate's window is flagged in its dossier.
    - Never scale twice: key each adjustment on `(call_id, ex_date)`.
3. **Market breadth and index valuation (context).**
    - Write an `nse` block into `out/market_context.json`: advances,
      declines, A/D ratio, 5-day and 10-day averages from `history_file`,
      NIFTY 50 PE/PB/dividend yield, and market mood if the tool exists.
    - Append one row per day to `history_file`. Show a percentile only once
      the file holds at least 60 days, and say "n/60 days" until then. Never
      fake a history.
    - The brief adds **one line**. For example:
      `NSE breadth: A/D 1.8 (5d 1.3) · NIFTY PE 22.4 (pct n/a, 12/60 d)`.
4. **FII/DII**, only if a tool provides it. Feed `official.flows_block()`
   through the existing `parse_fiidii`/`merge_flow_history` path (add an
   adapter if the shape differs), so `flows.available` becomes true from a
   permitted source. Do not touch the blocked URL.
5. **Breadth regime, in shadow only.** This targets the November miss, when
   the 50DMA regime lagged while NIFTY rose 9.55%.
    - Compute `breadth_regime`: `thrust` when the 10-day average of
      advances/(advances+declines) rises from below 0.40 to above 0.615 within
      10 sessions. Otherwise `firm` when the 10-day average is at least 0.55,
      `weak` when it is at most 0.45, and `neutral` in between.
    - Log it next to the live regime in `data/funnel.jsonl`.
    - The weekly review adds: days where the shadow and live regimes
      disagreed, and NIFTY's next 10-session return after each disagreement.
    - It **never** changes the live regime or any gate.

### A3. `stock_history` use

Use it **only** for the final candidates of a run (at most 10, one call
each, 3 months). Cross-check them against `prices.db`: close difference
above `close_diff_pct` on any shared day raises the existing data-quality
flag. Add delivery quantity or percentage to the dossier only if the tool
returns it. Do not rebuild the price store from MCP.

---

## Part B — Chart analysis (`scripts/chart.py`)

**Input and output.**
- Read OHLCV from `prices.frames()` (the price store), at least 200
  sessions. With fewer, the output is `insufficient history`.
- Run it for holdings, open calls and the shortlist, in both markets.
- Write `out/charts.json`. It is pure functions over lists and has no
  network.

**Features.** Every one is deterministic and has a fixture test:

| Feature                  | Definition                                                                                                                                                       |
|--------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| ATR14                    | Wilder, from high/low/close                                                                                                                                      |
| Trend                    | `up` if close > 50DMA > 200DMA and the 50DMA 10-session slope > 0; `down` if the mirror holds; else `sideways`                                                   |
| Swing pivots             | fractal high or low of 5 bars either side (reuse/extend `terminal.levels`, keep its behaviour for `/gp`)                                                         |
| Levels                   | pivots within 0.5×ATR clustered; level = cluster mean; `touches` = members; keep 3 nearest each side                                                             |
| `room_to_resistance_atr` | (nearest resistance with ≥ 2 touches − close) / ATR                                                                                                              |
| `target_vs_resistance`   | `blocked` when a level with ≥ 3 touches lies between entry mid and target, else `clear` (needs a plan; null otherwise)                                           |
| Extension                | (close − 20DMA) / ATR                                                                                                                                            |
| Breakout                 | close > highest close of the prior 55 sessions **and** volume ≥ 1.5× 50-day average                                                                              |
| Squeeze                  | 20-day Bollinger bandwidth in the lowest 20% of its 1-year values                                                                                                |
| RSI14 + divergence       | bearish if the last two swing highs make a higher price high with a lower RSI; bullish mirror                                                                    |
| Volume balance           | up-day volume ÷ down-day volume over 20 sessions                                                                                                                 |
| Relative strength        | 20- and 60-session return minus benchmark (NIFTY 50 `^NSEI`, S&P 500 `^GSPC`)                                                                                    |
| 52-week position         | (close − 52w low) / (52w high − 52w low)                                                                                                                         |
| `setup` label            | first match: `downtrend`, `extended` (extension > 2.5), `breakout`, `pullback` (trend up and close within 1 ATR above a ≥ 2-touch support), `range`, else `none` |

**Brief.** One compact line per candidate, for example:

```
CHART TCS: up · pullback · S 3,412 (3x, -0.6 ATR) R 3,690 (4x, +2.9 ATR) · RSI 48 · RS20 +1.2% · vol 1.3
```

**Analyst prompts** (`analyst_prompt_daily.md`, `analyst_prompt_us.md`): the
CHART line is evidence to weigh.
- Any level the report quotes must come from `charts.json`.
- A plan whose target sits beyond a level with 3 or more touches must say so
  in its thesis.
- Never derive levels by eye.

**Shadow checks.** Record per published call and per 🗳 near-miss, never
blocking:
- `target_blocked`: `target_vs_resistance == blocked`
- `extended_entry`: extension > 2.5
- `against_trend`: trend `down`

Store them in a new table `chart_shadow(call_id, pub_date, ticker, setup,
checks_json, would_block)` and add a nullable `chart_setup` column to
`calls`, migrated with `ALTER TABLE`, existing rows null. The weekly review
compares closed calls with `would_block = 1` against those with 0 on hit
rate and average return. It recommends turning a check into a gate only
after at least 20 closed calls in each group, and it never does so itself.

**Chart images.** For each final published pick (up to `chart.images_max`),
send one PNG to Telegram after the report. Reuse `terminal.render_chart`,
extended to draw entry band, stop and target lines, and reuse the existing
photo-sending path. Without matplotlib, skip the images with one log line;
the report must never fail because of a chart.

```yaml
chart:
  min_history: 200
  pivot_window: 5
  level_merge_atr: 0.5
  extended_atr: 2.5
  breakout_lookback: 55
  breakout_volume_x: 1.5
  images_max: 3
```

---

## Part C — SCMP headlines (config, plus one parser check)

1. Fetch the SCMP RSS index page (`https://www.scmp.com/rss`) and candidate
   feeds. Candidate IDs seen in searches: `5` (World), `92` (Business),
   `318200` and `12416` (economy). **Verify each by its channel `<title>`**
   before adding it.
    - Pick **at most 5** among World, China, Asia ("This Week in Asia"),
      Business or Economy, and Tech.
    - Skip topic feeds named after a person or company, and skip `321101`,
      which is curated from CNBC (CNBC World is already a source).
2. Add them to `news_feeds_world.publishers` with
   `note: "SCMP <section>, public RSS, headlines only (terms: docs/sources.md)"`.
3. Make sure the source label reads "South China Morning Post" (or "SCMP")
   and not a feed's topic title. Adjust `parse_feed()` only if needed, with a
   test.
4. Extend `news_channels.china.keywords` with "Hang Seng", "Hong Kong
   stocks", "rare earths", "rare earth", "overcapacity", "stimulus" (with a
   capital S, whole word as the matcher already does) and "property crisis".
   Add sectors only from the existing vocabulary.
5. Leave `news.per_feed` and `news_max_clusters` as they are, so the brief's
   token cost stays flat. Report the cluster count before and after on one
   real run.
6. Do not use SCMP excerpts (`description`), follow article links, or store
   anything beyond what `parse_feed()` keeps today.

---

## Part D — Owner's own chats (docs only)

In `docs/terminal.md` (or `docs/setup.md`), add a short section: the owner
can add the two NSE MCP URLs as custom connectors in claude.ai (Settings →
Connectors, Pro plan) and ask ad-hoc questions in chat. Say plainly that this
is separate from the pipeline: the pipeline's numbers come from Python only.

---

## Epoch

No live gate or regime changes, and the new checks are shadow only, so do
**not** bump `ruleset_version`. The analyst now sees NSE and CHART lines; put
the date in the changelog so future scorecards know when the context
changed.

## Resource budget

- At most 25 MCP calls per run (about 15 is typical).
- At most 30 s more wall time on the phone.
- No new pip dependency (matplotlib stays optional).

Measure with `scripts/ab_check.sh` before and after, and put both figures in
the changelog.

## Tests (critical tier, fixtures only, no network)

1. `mcp_initialize_keeps_session_id_and_sends_initialized`
2. `mcp_parses_json_and_sse_responses`
3. `mcp_tool_error_raises_and_403_stops_all_calls`
4. `mcp_daily_cache_reused_and_call_cap_enforced`
5. `nse_mcp_host_allowed_and_nseindia_website_still_blocked`
6. `missing_tool_mapping_disables_feature_with_brief_note`
7. `bulk_quote_feeds_close_mismatches`
8. `split_ex_date_scales_open_call_once`
9. `dividend_not_scaled_but_flagged`
10. `breadth_percentile_waits_for_60_days`
11. `breadth_shadow_never_changes_live_regime`
12. `chart_atr_trend_levels_from_fixture`
13. `chart_breakout_squeeze_divergence_from_fixture`
14. `chart_setup_label_order`
15. `target_beyond_3_touch_level_is_blocked_in_shadow_only`
16. `chart_short_history_is_insufficient_not_guessed`
17. `chart_image_skipped_without_matplotlib`
18. `scmp_feed_parsed_titles_only_with_source_label`
19. `scmp_headline_tags_china_channel`
20. `fii_dii_from_mcp_uses_existing_merge` (only if the tool exists; otherwise a test that flows stay unavailable with the reason)

Advisory: `nse_mcp_live_tools_list`, which runs only with `MS_LIVE=1`.

## Do not do these

- Do not scrape `www.nseindia.com`, `nsearchives.nseindia.com` or BSE, and
  do not remove their `not_allowed` entries.
- Do not use browser cookies, user-agent spoofing, or Node-based unofficial
  NSE packages (`stock-nse-india`, `icharshal/NSE-MCP`, Tapetide and the
  like).
- Do not give the headless analyst MCP tools (`--mcp-config`) in this task.
- Do not fetch SCMP article pages, get around the paywall, use stealth or
  browser fetchers, or keep excerpts.
- Do not let any chart, breadth or MCP feature block, size or rank a live
  call.
- Do not lower any existing gate threshold, and do not bump the ruleset.
- Do not set `ANTHROPIC_API_KEY`. Do not commit `.env`, `*.db`, `out/` or
  `data/` files (fixtures under `tests/fixtures/` are fine).
- Do not hard-code counts in docs.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/nse_mcp.py status
python3 scripts/chart.py TCS.NS          # prints the features
python3 scripts/news.py                  # cluster count; SCMP present
bash scripts/run_daily.sh --force
bash scripts/run_weekly.sh
bash scripts/ab_check.sh
python3 scripts/docs_check.py
```

Report:
- The Step 0 quotes.
- The real tool list, and which needs mapped.
- Whether FII/DII and delivery data exist.
- Close mismatches found on the first run.
- Any corporate actions hitting open calls.
- One real CHART line per market.
- SCMP feeds chosen, and cluster counts before and after.
- The time and call figures.
- A plain list of anything you could not build or verify.

## Deliver

- Full implementation (no TODOs), tests and their output, and
  `CHANGELOG-v3.21.md`.
- Docs per the `CLAUDE.md` impact map:
    - `docs/reference.md`: config keys (`nse_mcp`, `chart`), new scripts and
      the file map, `docs/sources.md`.
    - `docs/how-it-works.md`: data sources and the shadow checks.
    - `docs/reports.md`: the NSE line, CHART line, chart images and weekly
      shadow sections.
    - `docs/run-india.md`: the new stage.
    - `docs/setup.md` or `docs/terminal.md`: Part D.
- Commit message: plain and specific, with no Co-Authored-By or any Claude
  attribution.