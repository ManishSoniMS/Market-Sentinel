# v3.19 — World news, money flows, and a fetch policy for official data

**Epoch: unchanged (`v2.7`).** No gate, threshold or Python filter changed:
`costs.py`, `plan.py` and `pregate.py` publish or drop exactly the ideas they
did before. The analyst gets more context (the WORLD step) and must say how
world factors bear on each idea, but nothing new can block or admit an idea,
so `ruleset_version` is not bumped. If the scorecard shows a break around
this release, the WORLD step is the change to look at.

## World news, sorted by Python (`scripts/news.py`, new)

- Reads `news_feeds` (Indian markets, crypto) and the new `news_feeds_world`:
  Google News searches (Fed, US tariffs and India, China, OPEC, crude, rupee,
  foreign investors, RBI, ECB, BoJ, Middle East, Russia sanctions, Treasury
  yields; Indian and US editions) and public publisher feeds (BBC, CNBC, Al
  Jazeera, MarketWatch, NYT, ET, Mint, BusinessLine, OilPrice). Drops entries
  older than 36 hours; logs every feed.
- Same host: one request at a time, `news.per_host_gap_s` apart. Four
  parallel requests to news.google.com got a 429 on the first live run.
- Deduplicates headlines into stories (word overlap), tags each with its
  transmission channel from `news_channels` and the Indian and US sectors,
  tags holdings, open calls, value and shortlist names, scores them and
  writes the top `news_max_clusters` (25) to `out/news.json` with up to three
  links each. It also writes GDELT volume and tone, and the events ahead from
  `calendar/global_events.yaml` (new, tracked, needs updating each January).
- Company-name tagging bugs found on the live run and fixed before shipping:
  "Bank of" (Bank of Maharashtra) tagged every Bank of Japan story;
  "Shipping" (Shipping Corporation of India) tagged a Greek shipping firm;
  "Tata" (Tata Gold ETF) tagged a Tata Sons story. Names now match only as
  proper nouns, by their leading words, and group or fund-house names need
  their second word.
- The screener no longer collects headlines. `news.py` fills
  `market_context.json` `headlines` and `data_quality`, so the terminal, the
  lite-run check and the news-blind warning work as before.
- Feeds: the dead Yahoo feed is removed (404). CoinDesk answered 429 to every
  request (Vercel bot protection) and was replaced by Cointelegraph's public
  feed.

## Prices and flows that carry world news

- `market_context.json` `world`: US 10Y yield (also in basis points), dollar
  index, Brent, gold, India VIX, US VIX, USD/INR, each with level, 1-day and
  5-day change, through the price store (`world_levels` in config).
- `market_context.json` `flows`: FII/FPI and DII net cash-market flows, with a
  20-day history in `data/flows.json`, 5-day and 20-day totals and streaks.
  As shipped there is no allowed source (see below), so `available` is false
  and `note` says why.

## The fetch policy (`scripts/fetch.py`, new) and official data (`scripts/official.py`, new)

- One door for automated collection: domain allowlist
  (`scrape.allowed_domains`, each with a reason), robots.txt obeyed (an
  unreadable one means refuse), one request at a time per host with
  `min_gap_s`, a daily cache in `out/fetch_cache/`, and a 403 or 429 stops
  the host for the day. Redirects are checked hop by hop. No browser, no
  stealth, no proxies; a self-test fails if any appear in `scripts/`.
- `official.py`: parsers and checks for FII/DII flows, results as filed
  (XBRL; operating profit = PBT + finance costs - other income), shareholding
  (pledge up or promoter holding down by a point or more becomes a flag),
  bulk and block deals in watched names, and the exchange's daily close
  against Yahoo's.
- **No official source is fetched as shipped.** NSE's terms of use prohibit
  systematic or automated collection (checked December 2026); BSE answers
  scripts with 403; NSDL's FPI pages have no terms covering automated access
  and their robots.txt redirects to a contact page. Each one is listed under
  `scrape.not_allowed` with its reason. `python3 scripts/official.py status`
  shows them. Allowing one is the owner's decision.
- Wiring: `lifecycle.py build` attaches filed results and shareholding (and
  their flags) to a COPY of the dossiers. Attaching in place would have
  repeated each flag every day the 20-hour cache was reused.
  `earnings.py enrich` flags a reported quarter more than
  `official.results_diff_pct` from the filed one; the results block shows it.
- Bugs fixed in the first draft of `official.py` before it shipped:
  `shareholding_flags` read `pledged_pct_qoq_pp`, a key it never wrote (a
  KeyError on the first real data; test
  `shareholding_pledge_rise_becomes_a_flag`); the close cross-check called
  `prices.last_close()` with one ticker instead of a list.

## Scrapling: evaluated, not adopted

`pip install scrapling` (0.5.3) installs only the parser (lxml, cssselect,
orjson, tld, w3lib). Even the plain HTTP `Fetcher` needs the `fetchers` extra,
which pulls in playwright, patchright, browserforge and curl_cffi. The task
rule was not to adopt it if the plain fetcher needs a browser stack, and
every source here is CSV, JSON, XML or RSS, so the parser has nothing to do.
`requests` stays, behind `fetch.py`, so it can be swapped later.

## The analyst: a WORLD step

- `analyst_prompt_daily.md`, `_us.md` and `_weekly.md` all gain a WORLD step
  before any idea: the 1-3 world developments that matter, each with its
  channel and the sectors and holdings it affects. Every idea, value idea and
  holding verdict carries `world_factor` (helps, hurts or none). No world
  number may appear that is not in `market_context.json` or `news.json`. The
  lite run still fills `world` from the brief.
- `out/analyst_brief.json` gains `world`: levels, flows, the stories (only
  the run's own market's sectors, one link each), GDELT and events ahead.
- Reports: a **🌍 WORLD** block (at most 3 lines, event → channel → effect)
  under the regime line in the India and US briefings and in the weekly.
  The weekly also shows **🗓 Central banks and data** from the calendar
  file, rendered by Python.

## Run order

`run_daily.sh`: screener → **official.py run** → earnings scan → lifecycle →
value → **news.py india** → pre-gate → brief. `run_us.sh`: … value → **news.py
us** → pre-gate. `run_weekly.sh`: … value → **news.py weekly** → lessons check.

## Also

- `config_loader.read_yaml()`: the one YAML reader for tracked files other
  than config, so `news.py` passes the shared-loader self-test.

## Tests

Critical, fixtures only: `news_dedup_clusters_same_story_across_feeds`,
`news_channel_tagging_maps_keywords_to_sectors`,
`news_tags_holdings_and_candidates`, `news_top_clusters_are_capped_and_scored`,
`market_context_has_world_levels_and_20d_flows`,
`fetch_wrapper_refuses_domains_not_on_allowlist`,
`fetch_wrapper_obeys_robots_and_stops_on_403_429`,
`fetch_wrapper_never_uses_browser_or_stealth_modes`,
`exchange_results_vs_yahoo_difference_is_flagged`,
`shareholding_pledge_rise_becomes_a_flag`,
`global_events_calendar_parses_and_feeds_week_ahead`,
`prompts_require_world_step_and_no_unsourced_numbers`.
Advisory: `global_events_calendar_covers_the_next_month`.

## Not fixed here (reported)

`earnings.py` (NSE corporate announcements), `ipo_doc.py` and `ipo.py` (NSE
and BSE IPO endpoints) and `fetch_universe.py` (the NIFTY 500 list on
nsearchives) already call NSE or BSE directly with a browser User-Agent,
outside `fetch.py`. That conflicts with the NSE terms recorded under
`scrape.not_allowed`. Routing them through the policy would switch those
features off, so it is left to the owner.

## Fix: long-term countdown for gold and silver ETFs (v3.19.1)

- **Bug:** `portfolio.positions()` counted every lot down to long-term from a
  hard-coded 365 days. Gold and silver ETFs and foreign shares need 730. And
  `TATSILV.NS` was missing from `costs.non_equity_etfs`, so `plan.py` and
  `costs.py` also taxed it as Indian equity (Sec 112A rates and the ₹1.25
  lakh allowance). The brief told the analyst TATSILV was 33 days from
  long-term when about 400 were left, and that waiting would cut the tax.
- **Fix:** `portfolio.days_to_long_term()` takes the holding period from
  `plan.asset_class()` / `plan.long_term_days()`, the same source the tax
  maths uses. Crypto gets no countdown (Sec 115BBH has no long-term rate).
  `TATSILV.NS` is added to `non_equity_etfs`. On the live ledger: TATSILV
  33 → 398 days, TATAGOLD 243 → 608; equity holdings are unchanged.
- **Still list-based:** a gold or silver ETF missing from `non_equity_etfs`
  is still taxed as equity, silently. Add every one you hold.
- Test: `tatsilv_ltcg_countdown_uses_730_days_for_non_equity_etfs`.
- Epoch unchanged: an arithmetic correction, not a change to which ideas are
  published.

## Fix: INFY fair value, and statement currency in the own-history P/E (v3.19.2)

**Epoch: bumped to `v2.8`.** This changes which value ideas can be published.

- **Bug:** Yahoo files some companies' statements in a different currency
  from their share price: Infosys (INFY.NS) reports in USD and trades in INR.
  `lifecycle.valuation_present` divided the INR year-end price by USD
  earnings per share, so INFY's own 5-year median P/E came out at 1714.5
  (the real figure is 20.7). INFY then read as "cheap vs own history", and
  the value screen published a fair value of ₹2,313–₹1,28,759 with a 5,292%
  upside. The analyst caught it in the v3.19 live run.
- **Fix:** `statement_fx()` detects the mismatch (`financialCurrency` vs
  `currency`). Each year's earnings are converted at that year-end's rate
  (`fx_history`, through the price store), and a year with no rate is
  skipped. A mismatch with no rate history leaves the own-history P/E
  unknown and says why; it is never guessed. Dossiers record
  `past.statement_currency`, because the revenue and profit figures stay in
  that currency. The `yahoo_quarter` cross-check against the filed rupee
  figures converts at the quarter-end rate, or skips the comparison.
- **Guard:** new value rule `own_pe_implausible`. An own-history median P/E
  above `value.max_own_median_pe` (200) gets no fair value and fails the
  valuation-history rule, whatever the dossier's age. Today it catches the
  stale INFY entry in the 7-day universe cache, plus seven names whose early
  earnings were tiny (DEVYANI, ETERNAL, NYKAA, FACT, NUVOCO, POLICYBZR,
  PTCIL). Those used to read as "cheap vs own history" too.
- **Live:** the rebuilt INFY dossier gives own median P/E 20.7 against a
  current 16.0. INFY leaves the value list until Sunday's universe rebuild
  refreshes its cached dossier; with the corrected data it should come back
  with a sane fair value.
- Test: `infy_own_pe_converts_usd_statements_to_inr_price`; the rule is also
  added to `value_screen_applies_every_threshold`.
