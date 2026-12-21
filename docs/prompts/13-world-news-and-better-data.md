# Task 13 — World news, money flows, and better free data

Prerequisite: `CLAUDE.md` Part B rules. Do task 12 first (price cache
routing, shared config loader).

---

## Why

Today's news layer is seven RSS feeds, all Indian market news plus one crypto
feed (the Yahoo one is dead). Nothing covers the Fed, US tariffs, China,
oil-producing countries, wars or elections. These move Indian markets
through a handful of well-known channels:

| World event                            | How it reaches India                                     | Who feels it                                             |
|----------------------------------------|----------------------------------------------------------|----------------------------------------------------------|
| Fed rates, US yields, strong dollar    | Foreign investors pull money out of India; rupee weakens | Whole market, banks, rate-sensitives                     |
| Oil supply (Middle East, OPEC, Russia) | India imports most of its crude                          | Oil marketers, paints, airlines, tyres, inflation, rupee |
| US tariffs and trade policy            | Export demand                                            | IT services, pharma, textiles, auto parts, chemicals     |
| China growth, stimulus, dumping        | Metal prices; supply-chain shifts                        | Metals, chemicals, solar, electronics                    |
| Geopolitical shocks                    | Risk-off, gold up                                        | Market-wide; defence; gold                               |
| US tech and AI cycle                   | Outsourcing demand, valuations                           | IT services                                              |

It runs the other way too: Indian policy, RBI moves and election results
move the owner's US-listed and global holdings less, but they move the rupee,
which changes the rupee value of every US position.

The owner also wants **more and better data** and suggested the Scrapling
library. Read the Scrapling section carefully before using it.

## Part A — World news, with the cost under control

### Sources (free, and fine to read automatically)

- **Google News RSS search feeds** with world-economy queries, e.g. `Federal
  Reserve`, `US tariffs India`, `China economy`, `OPEC oil`, `crude oil
  prices`, `rupee dollar`, `foreign investors India`, `RBI policy`, `ECB`,
  `Bank of Japan`, `Middle East`, `Russia sanctions oil`, each with `when:1d`
  and both `gl=IN` and `gl=US` editions where useful. Put them in config
  `news_feeds_world:` so they can be edited without code changes.
- **Publishers' public RSS feeds** for world business news. Use only feeds a
  publisher offers for this purpose, check each one returns entries from the
  phone, and drop any that don't.
- **GDELT** (the free global news database) through its public document
  search API, for geopolitics: event volume and average tone for a few saved
  queries per day. One request per query, cached for the day.
- Remove the dead Yahoo feed, or replace it with a working one.

### Python does the sorting, so the analyst reads less, not more

More news means more tokens unless Python filters it first. Add
`scripts/news.py` (no LLM):

1. **Collect** every feed with the existing browser User-Agent and
   per-feed logging, and drop entries older than 36 hours.
2. **Deduplicate**: the same story appears in many feeds. Cluster headlines
   by normalised title similarity, and keep one entry per cluster with its
   source count. More sources means a bigger story.
3. **Tag each cluster** using a transmission map in config
   (`news_channels:`): keyword groups → channel (`fed_rates`, `oil`,
   `tariffs`, `china`, `geopolitics`, `rupee`, `rbi`, `ai_tech`, …) →
   affected Indian sectors and US sectors. Also tag any cluster that names
   a holding, open call, value candidate or shortlist company.
4. **Score** each cluster (sources × recency × whether it touches a holding
   or a mapped channel) and write `out/news.json` with the top
   `news_max_clusters` (default 25): one line each, its channel tags, the
   affected sectors and holdings, and up to 3 source links.
5. Feed `out/news.json` into the analyst brief (task 11). The analyst reads
   the clusters, not raw feeds.

### Market data that carries world news into prices

Add to `market_context.json`, from free data, through the price cache where
the data is a price series:

- US 10-year yield, dollar index, Brent crude, gold, India VIX, US VIX,
  USD/INR (each: level, 1-day and 5-day change);
- **foreign and domestic institutional flows**: the net daily buying and
  selling by foreign investors (FII/FPI) and Indian institutions (DII) in
  Indian cash markets, which the exchanges publish each evening. This is one
  of the biggest drivers of the Indian market; the November rally was led by
  foreign buying returning. Keep a 20-day history so the analyst sees the
  trend, not one day.
- A small **global events calendar** in a tracked YAML file
  (`calendar/global_events.yaml`): FOMC, ECB, BoJ, RBI meeting dates for the
  year; US CPI and jobs dates if a free source works. The week-ahead section
  reads it. Note in it that it needs updating each January.

### What the analyst must do with it

In `analyst_prompt_daily.md`, `analyst_prompt_us.md` and
`analyst_prompt_weekly.md`, add a **World** step before ideas:

- Name the 1–3 world developments that matter **today**, each with the
  channel it works through and which Indian (or US) sectors and which of the
  owner's holdings it affects.
- Every idea's thesis and every holding verdict must say whether a world
  factor helps or hurts it, if one applies. "None" is a valid answer.
- In the report, add a short **🌍 WORLD** block under the regime line: at
  most 3 lines, each `event → channel → effect on your book`.
- Python supplies all levels and flows. The analyst never states a number
  that isn't in `market_context.json` or `news.json`.

## Part B — Better free data, and where Scrapling fits

### What Scrapling is, and the line this project will not cross

Scrapling is a Python scraping library with three kinds of fetcher: a fast
HTTP fetcher, a full browser fetcher, and a "stealth" browser fetcher whose
stated purpose is getting past anti-bot protection (Cloudflare Turnstile and
similar). Its parser can also re-find elements after a website changes its
layout.

Rules for this project:

1. **Use only the plain HTTP fetcher and the parser.** No browser fetchers,
   no stealth mode, no `solve_cloudflare`, no CAPTCHA-solving services, no
   proxies to dodge blocks. Two reasons. A site that puts up an anti-bot wall
   has said it does not want automated access, and the project will not get
   around that. Also, the browser fetchers need a full Chromium or Firefox,
   which is heavy, may not run at all in proot on an old phone, and works
   against task 11.
2. **Only scrape sources whose terms allow automated access, or that publish
   the data for download.** Keep a per-domain allowlist in config
   (`scrape.allowed_domains`), each entry with a one-line note on why it's
   allowed (e.g. "publishes daily archive files", "public RSS"). Check
   `robots.txt` for every allowed domain at startup and obey it. Fundamentals
   aggregators whose terms forbid scraping stay off the list, whatever a tool
   can technically fetch.
3. **Be polite**: one request at a time per domain, at least 1–2 seconds
   apart, cache everything for the day, and stop on a 403 or 429 instead of
   retrying harder.

**Check the install first.** Find out what `pip install scrapling` installs
today. If the base package pulls in Playwright or a browser even for the
plain fetcher, **do not adopt it**. Keep `requests` and report back. If it
installs cleanly on the phone, use it as the fetch-and-parse layer for the
sources below, behind one small wrapper (`scripts/fetch.py`) so it can be
swapped out later.

### The better data is official, not scraped

The real improvement over Yahoo for Indian companies is the exchanges' own
published data. Prefer these, in this order:

1. **Quarterly results as filed** with the exchanges (they publish financial
   results in structured XBRL form). These are the company's own numbers,
   not an aggregator's. Use them for the latest quarter's revenue, operating
   profit and PAT in `earnings.py` and `lifecycle.py`, and keep Yahoo for the
   long history. Where both exist, compare them and flag differences larger
   than 2%, the same way the IPO task compares document and web figures.
2. **Daily FII/DII flows** (Part A).
3. **Shareholding patterns** each quarter: promoter holding and pledges, and
   foreign and mutual fund holdings, with their quarter-on-quarter change. Add
   them to the lifecycle dossier; a rising pledge or falling promoter holding
   becomes a flag.
4. **Bulk and block deals**: large trades by named funds, published daily.
   Tag a holding or candidate that appears.
5. **The exchanges' daily price files** as a cross-check on Yahoo for Indian
   closes. Flag any holding where the two differ by more than 0.5%.

For each source, find the current official URL from the exchange's own
website (they change), record it in config, and report which ones you could
reach from the phone and which you could not.

## Tests (critical tier, fixtures only)

1. `news_dedup_clusters_same_story_across_feeds`
2. `news_channel_tagging_maps_keywords_to_sectors`
3. `news_tags_holdings_and_candidates`
4. `news_top_clusters_are_capped_and_scored`
5. `market_context_has_world_levels_and_20d_flows`
6. `fetch_wrapper_refuses_domains_not_on_allowlist`
7. `fetch_wrapper_obeys_robots_and_stops_on_403_429`
8. `fetch_wrapper_never_uses_browser_or_stealth_modes` (source check)
9. `exchange_results_vs_yahoo_difference_is_flagged`
10. `shareholding_pledge_rise_becomes_a_flag`
11. `global_events_calendar_parses_and_feeds_week_ahead`
12. `prompts_require_world_step_and_no_unsourced_numbers`

## Do not do these

- Do not use Scrapling's browser or stealth fetchers, solve challenges, or
  rotate proxies.
- Do not scrape any domain that isn't on the allowlist, or whose terms forbid
  it.
- Do not send raw feeds to the analyst; send `news.json` clusters.
- Do not add a paid source or an API key without asking the owner.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/news.py && python3 -c "import json;d=json.load(open('out/news.json'));print(len(d['clusters']))"
bash scripts/run_daily.sh --force
python3 scripts/usage.py show      # token use must not rise more than ~15%
```

Report: which world feeds and official sources worked from the phone, what
Scrapling installed and whether you adopted it, the 🌍 WORLD block from the
live run, and the token change versus the last runs.

## Deliver

Full implementation, tests and output, changelog, and doc updates per the
`CLAUDE.md` impact map: `docs/how-it-works.md` (news pipeline, flows,
official data), `docs/reports.md` (🌍 WORLD block), `docs/reference.md`
(config, `news.py`, `fetch.py`, allowlist).