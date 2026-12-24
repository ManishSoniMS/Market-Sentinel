[← Back to README](../README.md)

# How Market Sentinel works

This document has two halves. **Part 1 is plain English** — no code, no
jargon, suitable for explaining the project to someone who does not program.
**Part 2 is the technical detail** — architecture, data contracts, every
script, and the reasoning behind each design decision.

---

# Part 1 — In plain English

## The problem it solves

Suppose you want to invest a small amount of money sensibly. To do that
properly, every single morning you would need to:

1. Look at a few hundred stocks and find the handful doing something
   interesting.
2. Read the overnight news on each one and work out whether the news helps or
   hurts.
3. Check whether the company is actually any good — profits growing, debt
   under control, not wildly overpriced.
4. Decide exactly what price to buy at, where to sell if you are wrong, and
   where to take profit if you are right.
5. Work out what you actually keep after brokerage, stamp duty, GST and tax —
   which is a surprising amount of arithmetic.
6. Remember what you decided last month, and be honest with yourself about
   whether it worked.

Nobody with a full-time job does all six steps every day. So most people skip
to step 4, buy something because it looked good on a chart or someone
mentioned it, and never do step 6 at all.

This system does all six steps, before the market opens, and sends the result
to your phone as a message you can read in two minutes.

## The core idea: two different kinds of thinking

The system has a strict split between two kinds of work, because they fail in
completely different ways.

**Judgement work** — reading news, weighing whether a rumour is credible,
deciding if a company's growth story is believable. This needs language
understanding. Claude does this.

**Arithmetic work** — what 0.1% brokerage plus 0.1% STT plus 18% GST on a
₹8,000 order comes to, whether a gain is taxed at 20.8% or 13%, whether your
₹1.25 lakh annual exemption is used up. This needs exactness. Python does
this.

The reason for the hard split: a language model can produce a confident,
fluent, completely wrong number, and you would never notice. Python either
computes the right figure or crashes. So the rule is absolute — **the model
is never allowed to do a sum that affects your money**, and the Python code
that does those sums has 83 automated tests behind it.

## What happens each morning

Think of it as an assembly line with seven stations.

**Station 1 — Self-check (2 seconds).** Before spending any time or any of
your Claude usage, the system tests its own arithmetic. If the tax maths is
broken, it stops here and tells you. Better a missing report than a wrong one.

**Station 2 — The screen (minutes, not tens of minutes).** Scores about 900
stocks (roughly 440 Indian, 460 US) on simple, mechanical measures: is it
trending, how volatile is it, is it near a high or a low, is volume unusual.
This is pure maths, no opinion. It throws away the 870 boring ones and keeps
about 50 worth a closer look.

Prices come from a local store (`data/prices.db`). The first run backfills a
year; later runs fetch only the days since the last cached one. A split or
dividend rewrites every past adjusted price, so each run re-reads the last
completed session it already holds and compares: if the close moved by more
than 0.1%, that ticker's year is refetched. The morning run screens India
only and the evening run US only, because each market has its own run; the
other market keeps its last list, labelled with its date.

**Station 2b — The pre-gate.** Before Claude sees the shortlist, Python
removes any candidate that *no* setup could ever get through the gates: it
builds the most favourable setup the gates allow (the farthest reachable
target, the tightest allowed stop, the lowest tax rate, the largest ticket)
and checks whether even that passes. A name that cannot is not researched,
and the funnel shows the count as `pre_gate`. Holdings, open calls, value
candidates and fresh reporters are never pre-gated.

The pre-gate also runs a **shadow** check that changes nothing: for each
candidate, could a trade work over the live 21-day window, and over
`max_hold_days.trade_long` (40 days)? The counts go into `out/pre_gate.json`
and each day's funnel line, and the weekly sums them. Switching a longer
trade window on would change which ideas get published, so it is the
owner's decision and a ruleset bump, never the code's.

**Station 3 — The background check.** For each survivor, it pulls several
years of financial statements and computes what the business has actually
done: were revenues and profits growing, are margins improving or shrinking,
how far has the share price fallen in its worst-ever stretch and how long did
it take to recover. It also compares today's valuation against that same
company's own history, which is far more useful than comparing it to the
sector.

**Station 4 — The research (the slow, clever bit).** Claude receives a
compact brief (`out/analyst_brief.json`: only the fields the prompt uses; the
full files stay on disk) and goes to work. Notes from earlier runs
(`out/research_cache/`) save it repeating a search done 18 hours ago: searching the news, checking earnings dates,
reading what analysts have said, judging whether a rumour has a credible
source. Then it picks at most three ideas — often zero — and for each one
writes down the entry price, the stop-loss, the target, the reasoning, the
risks, and what would have to go wrong.

Crucially, it must also list what it **rejected** and why. That list is what
tells you "the market offered nothing today" as opposed to "the rules blocked
something good".

**Station 5 — The gates.** Now Python checks Claude's homework against rules
that cannot be argued with:

- *Is this target physically reachable?* If a stock typically moves 2% a day,
  a 10% gain in three weeks is not a forecast, it is a wish. Rejected.
- *Is the stop-loss outside the daily noise?* A stop 1% away on a stock that
  swings 2% daily will be triggered by nothing at all. Rejected.
- *Does the label match the holding period?* A two-week trade cannot be
  labelled a long-term investment to dodge the rules that apply to trades.
- *Is there any profit left after costs?* Fees and tax come off first. If
  what remains is not worth the risk, the idea is dropped however good the
  story was.

A meaningful share of ideas die at this stage. That is the point.

**Station 6 — The money maths.** For each surviving idea: if you put in
₹8,000, these are the fees, this is what actually gets invested, this is the
price you need just to break even, and this is what lands back in your bank
account after costs *and* tax if the target is hit. Every figure net, nothing
hypothetical.

**Station 7 — Delivery.** It records what it recommended, so it can be graded
later, and sends the message to Telegram.

## Why it runs twice a day

The Indian market opens at 09:15 IST, so the India briefing runs at 07:15.

The US market opens at 19:00 IST (20:00 in winter). Running US analysis at
07:15 IST means working from prices that are already 11 hours stale — and on
a Monday morning, from Friday's closing prices, nearly three days old. So
the US gets its own run in the evening, 90 minutes before its own opening
bell.

The two sessions are deliberately separate, because a falling Indian market
says nothing about whether to buy an American stock. (This was a real bug
once: one shared "market mood" setting meant a weak NIFTY silently blocked
every US idea — exactly backwards, since owning both is supposed to protect
you when one falls.)

## Why it often recommends nothing

A no-trade day is a valid output and the system says so plainly.

Three reasons this is deliberate. Costs: on a ₹3,000 order, buying and
selling costs over 1% before you make a paisa, so marginal ideas lose money
by arithmetic. Capital: with a small account, five adequate ideas is worse
than one good one, because each one incurs those costs. Honesty: a system
that produces three ideas every single day is not finding three opportunities
a day, it is manufacturing confidence.

So on a quiet day you get the funnel instead: 50 screened, 5 considered, 0
published, and the reason each one was dropped.

## How it grades itself

This is the part most tools skip.

Every recommendation is recorded with its entry, stop and target. Each day
the system fetches real prices and checks what happened: did it hit the
target, hit the stop, or drift. Every Sunday you get a scorecard with the hit
rate, the average return per unit of risk, and a comparison against simply
buying the index.

It also measures two uncomfortable things. **Follow-through**: what share of
your actual money is in names it recommended — if that is low, its scorecard
and your returns are measuring different things. **Entry timing**: how far
underwater each call went before recovering, and what share closed down on
day one. That last number is currently 69.3% against a coin-flip baseline of
50%, which is how we know entries are genuinely mistimed rather than just
feeling that way.

The scorecard is allowed to say the system is losing. It currently does.

## What it costs to run

Nothing, beyond electricity. It runs on an old Android phone, uses free price
data, and uses the Claude Pro subscription you already pay for rather than
the metered API. One daily run fits comfortably inside Pro limits.

The two real costs are Pro usage (turns and tokens of the analyst calls) and
phone time and data (the price download). Both are logged per run to
`out/usage.jsonl`; `python3 scripts/usage.py show` prints the last ten, and
the weekly review carries one line (`⚙️ Last 5 runs: ...`). What reduces
them, in order: no US screen in the morning, the local price store, the
pre-gate, the compact brief, shared research notes, cached dossiers by kind
(holdings 20 hours, others 7 days), a `--max-turns` sized to measured runs,
and a *lite run* on a genuinely quiet day (no viable candidates, no value
candidates, no holding with news, results or an alert, no live IPO): the
analyst does the holdings review only, a report is still sent, and it says
"lite run — nothing needed full research today". Any doubt, such as a stale
screen, means the full run. None of this lowers `max_ideas`, the holdings
review, the news sources, or the model that does the main analysis. See
[Operations](operations.md#resource-use).

## What it deliberately does not do

- **Place orders.** You execute everything by hand. Given a 41% hit rate,
  this is the correct arrangement.
- **Suggest leverage, futures, options or penny stocks.** These are blocked
  at the prompt level.
- **Backtest.** This would be dishonest — the edge, if any, comes from news
  that Claude reads today, which cannot be reconstructed historically without
  peeking at the future. A backtest would produce an encouraging number that
  means nothing.
- **Hide its failures.** The scorecard, the funnel and the attribution
  analysis all exist to make bad performance visible.

---

# Part 2 — Technical detail

## World news, flows and official data

Most of what moves Indian prices starts outside India, and reaches it
through a handful of channels:

| World event                            | How it reaches India                                     | Who feels it                                             |
|----------------------------------------|----------------------------------------------------------|----------------------------------------------------------|
| Fed rates, US yields, strong dollar    | Foreign investors pull money out of India; rupee weakens | Whole market, banks, rate-sensitives                     |
| Oil supply (Middle East, OPEC, Russia) | India imports most of its crude                          | Oil marketers, paints, airlines, tyres, inflation, rupee |
| US tariffs and trade policy            | Export demand                                            | IT services, pharma, textiles, auto parts, chemicals     |
| China growth, stimulus, dumping        | Metal prices; supply-chain shifts                        | Metals, chemicals, solar, electronics                    |
| Geopolitical shocks                    | Risk-off, gold up                                        | Market-wide; defence; gold                               |
| US tech and AI cycle                   | Outsourcing demand, valuations                           | IT services                                              |

It runs the other way too: Indian policy and RBI moves barely move US prices,
but they move the rupee, which changes the rupee value of every US holding.

**The news pipeline (`news.py`, no model).** More feeds would mean more
tokens if the analyst read them raw, so Python sorts first:

1. *Collect* every feed in `news_feeds` (Indian markets, crypto) and
   `news_feeds_world` (Google News searches such as "Federal Reserve" or
   "US tariffs India" in the Indian and US editions, plus public publisher
   feeds), one request at a time per host, dropping entries older than 36
   hours. Every feed's result is logged.
2. *Deduplicate*: the same story runs in many feeds. Headlines are grouped
   by word overlap; each story keeps its distinct outlets. More outlets
   means a bigger story.
3. *Tag* each story with the channels in `news_channels` (keyword groups ->
   channel -> Indian and US sectors), and with any holding, open call, value
   candidate or shortlist name it mentions. A company name matches only as
   a proper noun, and only by words a headline would use ("Bank of
   Maharashtra", never "Bank of"); a ticker of fewer than three letters
   never matches.
4. *Score* (outlets x recency x channel/holding weights) and write the top
   `news_max_clusters` to `out/news.json`, each with up to three links.

`out/news.json` also carries GDELT news volume and tone for a few saved
geopolitical queries, and the central-bank and US data dates for the days
ahead from `calendar/global_events.yaml` (tracked; it needs updating each
January, and says so when it no longer covers the window). The analyst brief
carries the stories, trimmed to the run's own market's sectors.

**Prices that carry world news.** `market_context.json` gains `world`: the US
10-year yield, dollar index, Brent, gold, India VIX, US VIX and USD/INR, each
with level and 1-day and 5-day change (a yield also in basis points), read
through the price store. And `flows`: foreign (FII/FPI) and domestic (DII)
net buying in Indian cash markets, kept as a 20-day history in
`data/flows.json` with totals and streaks computed by Python. When the flows
source is not allowed (see below), `flows.available` is false and `note`
says why; the analyst then says "flows unavailable" and never estimates.

**What the analyst does with it.** All three prompts have a WORLD step
before any idea: name the 1-3 developments that matter today, each with its
channel and the sectors and holdings it affects; every idea and holding
verdict says whether a world factor helps or hurts it (`world_factor`, "none"
is valid); and no world number may appear that is not in
`market_context.json` or `news.json`. The report shows it as the 🌍 WORLD
block ([reports.md](reports.md#the-world-block)).

**The fetch policy (`fetch.py`).** Every automated request to a data
website goes through one door, which refuses unless the domain is on
`scrape.allowed_domains` with a one-line reason; obeys that host's
robots.txt (unreadable means refuse); makes one request at a time per host,
at least `min_gap_s` apart; caches everything for the day; and on a 403 or
429 stops that host for the rest of the day instead of retrying. Redirects
are followed by hand so every hop is checked. There is no browser, no
stealth mode, no challenge solving and no proxy: a site that walls off
scripts has said no, and a self-test fails if any of that appears in the
code.

**Official exchange data (`official.py`).** The better data for Indian
companies is what the exchanges publish: results as filed (XBRL), FII/DII
flows, quarterly shareholding, bulk and block deals, and the daily price
file. `official.py` has the parsers and the checks: a filed quarter that
differs from Yahoo's (in the dossier) or from the analyst's reported figure
(in the results block) by more than `results_diff_pct` is flagged, with the
filed number preferred; a promoter pledge rising or a promoter holding
falling by a point or more becomes a dossier flag; deals in a watched name
are tagged; an exchange close more than `close_diff_pct` from Yahoo's is
listed. As shipped, none of these sources is fetched: NSE's terms of use
prohibit systematic or automated collection, BSE answers scripts with 403,
and NSDL's FPI pages have no terms covering automated access. Each is listed
under `scrape.not_allowed` with its reason, and `python3 scripts/official.py
status` prints them. Allowing one is the owner's decision, after reading the
site's terms; the code then works without further change.

**NSE's MCP servers (`nse_mcp.py`, `nse_context.py`).** NSE publishes its own
MCP servers for third-party applications; they are a different host from the
blocked website, and the one NSE channel meant for programs
([sources.md](sources.md)). Python calls them over HTTPS (no Node, no new
dependency) in the official-data stage of the India run: previous-day exchange
closes for holdings, open calls and the shortlist feed `close_mismatches()`;
corporate actions (5 days back, 30 ahead) go into dossiers, and a split or
bonus rescales an open call's entry band, stop and target once, keeping the
originals in `call_adjustments` (Yahoo's history is back-adjusted, so an
unscaled stop would show a fake hit); a dividend of 1% of price or more is
flagged, never scaled. Market breadth and NIFTY valuation go into the `nse`
block of `market_context.json` and one brief line, and each day is appended to
`data/nse_history.jsonl`: a percentile of our own history shows only from 60
days. The analyst never gets MCP tools. Neither server offers FII/DII or
delivery data, so flows stay unavailable.

**Chart analysis (`chart.py`).** Levels, trend and setup labels are computed
from the price store and written to `out/charts.json`; the brief carries one
`CHART` line per name and the analyst may only quote levels from them. Three
checks run in shadow and block nothing: `target_blocked` (a level with 3 or
more touches between entry and target), `extended_entry` (extension above 2.5
ATR) and `against_trend`. They are stored per call in `chart_shadow` and
compared weekly on closed calls; a recommendation needs 20 closed calls in
each group, and even then turning one into a gate is the owner's decision. A
second shadow, the breadth regime (`thrust`, `firm`, `neutral`, `weak`), is
logged beside the live regime in `data/funnel.jsonl` and never changes it.

## Architecture

Three processes, no server, no database server, no web framework.

```
┌─ cron (Termux, outside proot) ─────────────────────────────────┐
│  15 7  * * 1-5   run_daily.sh    India pre-open                │
│  30 17 * * 1-5   run_us.sh       US pre-open (gate decides)    │
│  30 18 * * 1-5   run_us.sh       US pre-open (gate decides)    │
│  0  9  * * 0     run_weekly.sh   scorecard + week ahead        │
│  */15 7-23 * * * portfolio.py poll   Telegram command intake   │
│  0 7 * * *       portfolio.py listen  answers in seconds       │
└────────────────────────────────────────────────────────────────┘
                              │
              proot-distro login ubuntu -- bash -lc ...
                              ▼
┌─ Ubuntu (proot container) ─────────────────────────────────────┐
│                                                                │
│  self_update.sh ──────── pull verified code from GitHub, or    │
│         │                keep the last good (writer only)      │
│  tests/run_tests.py ──── fail closed on critical failures      │
│         │                                                      │
│  ipo.py docs ─────────▶ out/ipo_docs/ (India; SEBI RHP list)   │
│  screener.py ─────────▶ out/market_context.json                │
│         │               out/shortlist.json                     │
│  official.py ─────────▶ out/official.json (fetch.py policy;    │
│         │               NSE MCP stage -> context `nse` block)  │
│  chart.py ────────────▶ out/charts.json (CHART lines)          │
│  lifecycle.py ────────▶ out/lifecycle.json                     │
│  news.py ─────────────▶ out/news.json (+ market_context heads) │
│  brief.py ────────────▶ out/analyst_brief.json                 │
│  portfolio.py export ─▶ out/portfolio.json                     │
│  risk.py analyse ─────▶ out/risk.json                          │
│  intl.py analyse ─────▶ out/intl.json                          │
│  tracker.py export ───▶ out/open_calls.json                    │
│         │                                                      │
│         ▼                                                      │
│  claude -p "follow analyst_prompt_*.md"   ← reads all of above  │
│         │                                  (JSON contract out)  │
│         ▼                                                      │
│  out/report.json  /  out/report_us.json                        │
│         │                                                      │
│  ipo.py docs --late ─── India: documents the analyst pointed to│
│  ipo.py enrich ──────── India: quote check + verdict gate      │
│  costs.py enrich ──── gates + net-of-cost figures              │
│  plan.py enrich ───── rupee-exact deployment block             │
│  tracker.py log ───── record calls for later grading           │
│  send_telegram.py ─── render + chunked HTML delivery           │
│  archive_reports.py ─ today's report files, for the GUI        │
│  sync.sh push ─────── encrypted state → private git repo       │
└────────────────────────────────────────────────────────────────┘
```

**Why files instead of function calls.** Every stage hands off through a JSON
file in `out/`. This means any stage can be re-run alone, the exact input to
a bad report is still on disk afterwards, and the headless Claude process —
which has its own sandbox and no shared memory — can read inputs and write
outputs through the only interface it has. The cost is disk I/O, which is
irrelevant at this scale.

## The division of labour, precisely

| Concern                                 | Owner                        | Why                                           |
|-----------------------------------------|------------------------------|-----------------------------------------------|
| Which stocks are interesting            | `screener.py`                | Mechanical, reproducible, no judgement needed |
| Multi-year fundamentals                 | `lifecycle.py`               | API data; the model would hallucinate figures |
| Collecting, deduplicating, tagging news | `news.py`                    | Mechanical; keeps raw feeds out of the prompt |
| Which world events matter today         | Claude                       | Needs judgement                               |
| News, sentiment, rumour credibility     | Claude                       | Needs language understanding                  |
| Thesis, entry/stop/target levels        | Claude                       | Needs judgement                               |
| Whether those levels are sane           | `costs.py`                   | Must be unarguable                            |
| Fees, tax, position sizing, FX          | `plan.py`                    | Must be exact                                 |
| Grading past calls                      | `tracker.py`, `scorecard.py` | Must be immune to optimism                    |
| Fetching the IPO offer document         | `ipo_doc.py`                 | The company's own RHP, not a web summary      |
| Reading it and quoting facts            | Claude                       | Needs language understanding; page + quote    |
| Checking quotes, units, P/E, markup     | `ipo_doc.py`                 | Must be unarguable; a bad quote is unverified |

IPOs follow the same split. Python finds the issues in SEBI's filing lists
(the RHP list; the draft list only for a known name with no RHP), downloads the
offer document and indexes it; the analyst reads the listed pages and writes each fact with its page and
an exact quote; Python then confirms the quote is on that page and the number
is in the quote before the fact counts. Web figures are compared with the
document and may raise a question, never overrule it. An `APPLY` is allowed
only when the document was read and the issue split, latest profit and
revenue, EPS and the peer table are all verified; otherwise it becomes
`NEUTRAL` with the reason, and the log keeps both verdicts.

The boundary is enforced in `CLAUDE.md`, which the headless process reads
every invocation: *"Python owns all arithmetic: fees, tax, position sizing,
FX conversion, affordability. You supply research and judgement, not sums."*

## The scripts

| Script                         | Role                                                                                                                                                                                                                                                                                                                                           |
|--------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `screener.py`                  | Downloads 1y OHLCV for the universe, computes RSI/ATR/SMA/volume metrics, scores a TRADE and an INVEST score per name, writes the shortlist. Also builds market context: indices, world levels (yields, dollar, oil, gold, VIX, USD/INR), FII/DII flows, commodities, crypto, and a **per-market regime** (India from NIFTY, US from S&P 500). |
| `news.py`                      | Collects every news feed, deduplicates headlines into stories, tags each with its transmission channel, sectors and the holdings it names, scores them, adds GDELT tone and the global events ahead: `out/news.json`.                                                                                                                          |
| `fetch.py`                     | The one door for automated data collection: domain allowlist with reasons, robots.txt, one polite request at a time per host, daily cache, stop on 403/429.                                                                                                                                                                                    |
| `nse_mcp.py`, `nse_context.py` | NSE's MCP servers called from Python: official closes, corporate actions, breadth, NIFTY valuation, history cross-check.                                                                                                                                                                                                                       |
| `chart.py`                     | Deterministic chart features, setup labels and shadow checks from the price store.                                                                                                                                                                                                                                                             |
| `official.py`                  | Official exchange data through `fetch.py`: FII/DII flows, filed results (XBRL), shareholding and pledge flags, bulk and block deals, exchange-close cross-check.                                                                                                                                                                               |
| `value.py`                     | Value screen over the whole India universe: durability, ROE, debt/equity (not for banks), cash flow, valuation against the name's own history; fair-value range, after-tax upside, staged-buying plan; target-weight rebalance lines for gold and silver. Writes `out/value.json`.                                                             |
| `lessons.py`                   | Reads `data/lessons.md` (never edits it): each lesson's date, evidence count and regime state(s); flags unscoped and stale (older than 8 weeks) lessons.                                                                                                                                                                                       |
| `lifecycle.py`                 | Per-asset dossier: revenue/profit trajectory, margin direction, loss years, one-off-profit detection, max drawdown and recovery months, valuation vs the asset's own 5y median, sector PE median, debt direction, interest coverage, consensus spread, and an 8-component durability score. Cached ~20h.                                       |
| `earnings.py`                  | Finds every universe company that reported in the last few sessions (NSE filings, Google News, Nasdaq calendar), measures the price reaction, computes result growth and the stance, and lists reporters due in the next five sessions.                                                                                                        |
| `costs.py`                     | Round-trip cost models per venue and ticket size; the geometry, patient-entry, post-earnings, ETF-premium, classification, stop-cap, risk-budget and net-edge gates; the funnel record.                                                                                                                                                        |
| `plan.py`                      | Rupee-exact buy/sell planning. FIFO lots, marginal tax against the real annual book, Sec 112A allowance, set-off ordering, per-asset holding periods, FX with per-transaction stored rates, cash ledger.                                                                                                                                       |
| `tracker.py`                   | Append-only call log in SQLite; daily evaluation against real prices; time exits; runaway cancellation; exports for the analyst.                                                                                                                                                                                                               |
| `scorecard.py`                 | Weekly performance by segment and ruleset epoch, index benchmarks, invariant guards on cumulative counters.                                                                                                                                                                                                                                    |
| `attribution.py`               | Follow-through, P&L attribution between system picks and your own, maximum adverse excursion.                                                                                                                                                                                                                                                  |
| `risk.py`                      | Factor regression, correlation clustering, risk contribution vs capital weight, historical VaR, scenario stress tests.                                                                                                                                                                                                                         |
| `portfolio.py`                 | Telegram command intake (`/buy`, `/sell`, `/wallet`, `/fx`…), the transaction ledger, FIFO-derived positions, price resolution.                                                                                                                                                                                                                |
| `terminal.py`                  | Sentinel Terminal: `/des`, `/fa`, `/rv`, `/gp`, `/hp`, `/eqs`, `/wei`, `/most`, `/eco`, `/ern`, `/n`, `/port`, `/dvd` answered from local caches with no Claude call; `/ask` is the only one that uses Claude (off by default). See [terminal.md](terminal.md).                                                                                |
| `pricecache.py`                | `out/price_cache.json`: a year of close and volume per screened name, written by the screener from the download it already makes; a cache miss fetches one name.                                                                                                                                                                               |
| `intl.py`                      | Route cost comparison by amount, AMFI NAV premium checks on India-listed global ETFs, crossover analysis.                                                                                                                                                                                                                                      |
| `compliance.py`                | Daily foreign-asset snapshots (peak value cannot be reconstructed later), LRS remittance log, Schedule FA figures.                                                                                                                                                                                                                             |
| `ipo.py`                       | Mainboard IPO affordability, allotment probability, net-of-tax listing gain, expected value.                                                                                                                                                                                                                                                   |
| `ipo_doc.py`                   | Downloads each live issue's RHP, locates its standard sections, checks every analyst fact against the page it cites, converts units to ₹ crore, computes P/E and pre-IPO markup, and caps an unverified `APPLY` at `NEUTRAL`.                                                                                                                  |
| `market_calendar.py`           | NSE/NYSE open/closed, the US session in IST, and the DST-aware slot gate. NYSE holidays are **computed from rules**, not read from a list.                                                                                                                                                                                                     |
| `send_telegram.py`             | Renders each report type; chunks on line boundaries so HTML tags never split; non-zero exit on delivery failure.                                                                                                                                                                                                                               |
| `self_update.py`               | First step of every run on the writer: run lock, clean-tree and branch checks, fetch, fast-forward or a rebase of the phone's state-only commits, `pip install` on a changed `requirements.txt`, the critical self-tests on the new code, rollback to the last good commit with a Telegram alert.                                              |
| `config_loader.py`             | The one config reader: `config.yaml` with the gitignored `config.local.yaml` (your capital, slab, broker) deep-merged over it.                                                                                                                                                                                                                 |
| `prices.py`                    | `data/prices.db`, the one price store. The screener backfills a year once and then fetches only new days; every other script reads through `frames()` / `last_close()`, batched, and a name refreshed within `fresh_minutes` costs no request.                                                                                                 |
| `state.py`, `sync.sh`          | Text dumps of the databases, AES-256 encryption of the holdings dump, push/pull against a private git repo.                                                                                                                                                                                                                                    |
| `gui_server.py`, `gui_api.py`  | The local GUI server and its endpoints ([gui.md](gui.md)). It computes through the same modules as the pipeline and writes through the same code as Telegram. |
| `archive_reports.py`           | Copies the day's report files into `out/archive/`; never fails a run. |
| `doctor.sh`                    | Environment, packages, network, secrets, delivery, data, self-test, git and scheduler checks, each with its exact fix.                                                                                                                                                                                                                         |

## The gates, with their actual thresholds

All configurable in `config.yaml`. These are the rules Claude cannot talk its
way past.

**Geometry gate** — the fix for a documented 0W/7L run of swing trades.

```
target_distance ≤ 0.85 × (atr_pct × √hold_days)
stop_distance   ≥ 1.8  × atr_pct
hold_days = 21 (trade) | 30 (crypto) | 90 (invest, capped)
```

The first line asks whether the move is plausible given how much the stock
actually moves. The second puts the stop outside one day's normal range.
With unknown volatility the gate **fails closed** — an unmeasured idea is not
a publishable idea.

### The RECOVERY state

A V-shaped rebound keeps the 50-day average falling for weeks, so "above a
rising 50DMA" called the November 2026 rally NEUTRAL for days. `screener.py`
therefore computes RECOVERY per market (index above its 20 and 50-day
averages while the 50DMA still falls, or breadth, the share of the universe
above its own 50DMA, crossing above 50% within 15 sessions, or a 10-session
return above 5%). In RECOVERY swing longs are allowed at 0.75x size, and the
patient-entry gap is 0.25 ATR instead of 0.5, because the 69.3% day-one-red
figure was measured on a falling tape. Lessons name the regime state they were
learned in and the analyst may cite one only in those states.

### The value section and its gate

`value.py` screens the India universe from the dossiers (durability, ROE,
debt/equity except banks and NBFCs, three years of positive operating cash
flow, cheap or in line against the name's own history, and either 15% below
its 52-week high or a PEG under 1.2), computes a fair-value range (latest EPS
x own 5-year median P/E, and x sector median P/E) and the upside to the
midpoint after long-term capital gains tax. The analyst judges why it is
cheap, whether that is a value trap, moat, management, and writes a checkable
thesis-break condition. `value_verdict()` in `costs.py` replaces the swing
geometry gate and stop caps for `section: "value"`: dossier present, durability
and upside above their minimums, cheap against its own history, and a
thesis-break sentence. The market regime does not block it. Buying is staged
(40/30/30 at 0, 5 and 10% below the publication price, or after 30 days),
sized from planning capital with a per-name cap; the total-book cap only flags.
Each tranche is tracked on its own against NIFTY 50, with the NIFTY close
stored the moment the tranche fills.

**How the fair value is built.** The own-history median P/E leaves out
any year whose EPS was below `value.min_eps_ratio_for_pe` (0.6) of the
latest full year, and needs `value.min_pe_years` (3) years left, or there is
no median and no fair value. A collapsed-profit year has a huge P/E, and its
median times today's recovered EPS overstates value: Lupin's 5-year median
came out at 32.9 because of FY23 (P/E 67) and FY24 (P/E 38), and the screen
showed +125%. Each dossier keeps the yearly EPS, price and P/E with the reason
a year was left out (`present.pe_history`). Cyclicals (sectors in
`value.cyclical_sectors`, or an industry matching
`value.cyclical_industry_words`: metals, mining, aluminium, steel, copper,
coal) are valued on the **average EPS of the years on file**, not the
latest, and the card says `cyclical — normalised EPS`. Finally, an after-tax
upside above `value.max_plausible_upside_pct` (60%) is more often a
distorted fair value than a bargain: the idea goes to YOUR CALL with the
reason `fair value likely distorted (+X%)` instead of the value book. A
dossier cached before this method carries no `pe_method` marker; it gets no
fair value (rule `pe_history_stale`) and the next build refetches it.

The rule is strict on fast growers. Earlier years below 0.6x of today's
EPS are left out, so a business that grew quickly (Kalpataru: EPS 25.8 to
60.9 in four years) has too few years left and gets no fair value. That is
the price of never paying for a median inflated by small early earnings.

### Two kinds of gates

**Quality gates** ask whether the setup is sound: classification, geometry,
patient entry, ETF premium, stop cap, net R:R, net edge, the post-earnings
rules. They decide what the system **endorses**. In `advise` mode the best
failures are still shown in YOUR CALL, never endorsed, and followed as paper
calls so the scorecard can tell whether a gate is too strict.

**Owner's-choice limits** are about how much money and how many positions:
the portfolio governor, `max_alloc_pct_per_*`, the IPO budget, concentration.
They never hide an idea; they attach a flag.

**The invariant gate** (`invariant`, v3.23) belongs to neither kind. F&O,
MCX, leveraged or inverse products, penny stocks (under Rs 50 or $5) and
multi-day equity shorts are dropped from every section before any other gate,
published or not, and never reach YOUR CALL. A pending fraud or regulatory
action additionally keeps an idea out of YOUR CALL; that check matches
keywords in free text, so it does not drop published ideas.

Ticket size follows capital: `plan.effective_capital()` × the idea's own
`alloc_pct`, within the floor and cap, and the cost model is evaluated at that
ticket. This changed which ideas pass the net-profit gate, so
`ruleset_version` became `v2.7`; the v2.6 sample stays in the all-time and
by-epoch scorecard lines.

`v2.8` changed the value screen. A company whose statements are filed in
another currency than its share price (Infosys: USD statements, INR price)
now has its historic earnings converted at each year-end rate before its
own-history P/E is computed; before, INFY's came out at 1714.5 and it read as
"cheap vs own history". And an own-history median P/E above
`value.max_own_median_pe` (200) fails the new `own_pe_implausible` rule:
such a figure is bad data, or a company whose early earnings were too small
for its own history to mean anything (Nykaa, Eternal).

`v2.9` made the invariant gate apply to published ideas. Before, it ran only
on near-misses, so a penny stock or a leveraged ETF that cleared the quality
gates would have been published.

### The post-earnings setup

A good result tends to keep drifting for days, but buying the day-one jump is
what produced 69.3% day-one-red calls. So the pipeline spots every fresh
result (`earnings.py scan` runs before the dossiers are built, which also
forces a fresh dossier for each reporter), explains it on day one as 👀 WATCH,
and only a later pullback can become a 🎯 SETUP. The gate in `costs.py` drops an
idea tagged `setup: "post_earnings"` unless `out/earnings.json` confirms the
reporter, the reaction beat its index by `min_reaction_atr` ATRs on
`min_volume_multiple` times the volume, today is inside the entry window
(sessions 2-10, never the reaction day), the stop is below the reaction-day low,
and the result shows revenue and operating-profit growth without mainly
one-off profit. Geometry, patient-entry and stop caps still apply in full. In a
BEARISH market for the stock's own regime the allocation is halved (or the idea
dropped if `allow_in_bearish` is off). Its timing rule replaces lesson L6 for
this setup only; L6 still governs everything else. Results are measured by
`setup` in the scorecard and attribution, without a ruleset bump.

**Classification gate** — the label must match the stated horizon. `invest`
requires horizon ≥ 3 months *and* validity ≥ 10 days; `trade` means ≤ 2
months. This exists because the analyst learned to label two-week swings as
"invest" to borrow the longer geometry window and escape the 21-day time exit.

**Stop-distance caps** — trade ≤ 8%, invest ≤ 12%, short ≤ 3%, crypto ≤ 10%.
A wider stop means the idea is wrong-sized for this account. (One −20% stop
once erased three winners.)

**Risk budget** — `alloc_pct × stop_distance_pct ≤ 120`, i.e. at most ~1.2%
of capital at risk per idea. Allocation is scaled down automatically to fit
rather than the idea being dropped.

**Net-edge gate** — costs and tax are subtracted first; what remains must
clear `min_net_target_pct` (3% India, effectively 5% for US where FX adds ~2%
round-trip) and a minimum net reward-to-risk of 1.2.

**The loss side gets its real tax credit.** A win is taxed, so a loss should
be credited with the tax it would actually save, and only that. The credit is
the year's tax with and without the loss at the stop (`plan.tax_on()` over
`plan.realised_this_fy()`), so a short-term loss offsets short-term gains
first and then long-term, after the Sec 112A allowance. With no realised gains
this year the credit is zero, and the reward-to-risk is exactly what it was.
Crypto losses and intraday short losses get no credit (Sec 115BBH; speculative
losses offset only speculative income). If the portfolio book cannot be read,
there is no credit.

**Regime gate, per market** — if a market's own index is below a falling
50DMA, no new swing longs *in that market*. India is judged on NIFTY, the US
on the S&P 500, crypto on BTC. Cross-market blocking is explicitly forbidden.

**Portfolio governor** — advisory by default. Past 10 open calls, every new
idea must carry a `swap_suggestion` naming which existing position to exit to
fund it. It advises rather than censors, because starving the owner of
information is its own failure mode.

## Tax, precisely

The part most likely to be quietly wrong elsewhere.

| Asset class          | Long-term after | Long-term rate             | Short-term rate  | ₹1.25L allowance          |
|----------------------|-----------------|----------------------------|------------------|---------------------------|
| Indian listed equity | 365 days        | 13% (Sec 112A)             | 20.8% (Sec 111A) | Yes                       |
| Foreign shares       | **730 days**    | 12.5% (Sec 112)            | Slab (~31.2%)    | **No**                    |
| Gold/silver ETFs     | **730 days**    | 12.5%                      | Slab (~31.2%)    | **No**                    |
| Crypto (VDA)         | n/a             | 31.2% flat                 | 31.2% flat       | No, and no set-off at all |
| Intraday shorts      | n/a             | Speculative income at slab |                  | No                        |

Three details that are easy to get wrong and are implemented here:

1. **The Sec 112A ₹1.25 lakh allowance is annual and narrow.** It applies to
   Indian listed equity only. Tax is therefore computed **marginally** — the
   whole year with and without the sale — because a flat per-trade rate is
   wrong the moment an allowance or a carried loss is in play.
2. **Set-off ordering follows the Act.** Short-term losses offset short-term
   gains first, then long-term; long-term losses offset long-term only;
   eight-year carry-forward is tracked.
3. **Crypto losses offset nothing** — not other coins, not equity, no
   carry-forward (Sec 115BBH). The unusable amount is reported explicitly,
   because seeing that figure is the strongest argument against active crypto
   trading.

FX is handled per transaction leg: each trade stores the USD/INR rate used,
cost basis converts at the purchase rate and proceeds at the sale rate, so
what is taxed is the rupee gain *including* currency movement. Indian law
values a foreign-share transaction at the SBI TTBR of the last day of the
preceding month, so `/fx 88.50` lets you stamp the exact legal rate before
registering a trade.

## Measurement honesty

Three mechanisms exist specifically to stop the system flattering itself.

**Ruleset epochs.** `config.yaml` carries `ruleset_version`. When the rules
change materially the epoch is bumped, and the scorecard reports that epoch
separately while preserving all-time history. This allows honest "did the fix
work" measurement without erasing the past — and the epoch is deliberately
*not* bumped for changes that do not affect which ideas get published, since
that would reset the sample and measure nothing.

**Invariant guards.** Cumulative counters can only grow. A lifetime trade
count that falls week over week is not a bad week, it is a bug — and it
shipped once, when the all-time figure silently reused a 7-day filter. The
guard alarms in the report rather than printing a prettier wrong number.

**The funnel.** Every run records screened → considered → proposed →
published, with each drop attributed to a named gate and each rejection to a
named stage. This is what distinguishes a quiet market from an
over-restrictive ruleset.

## Failure design

The guiding principle, learned the hard way: **every bug this system has
shipped was silent.** A cumulative counter that decreased, a geometry gate
that failed open, an HTML tag sliced in half by a message chunker, US dollar
prices written into rupee tax buckets. None raised an exception at the point
of damage; each produced plausible, wrong output.

So robustness here means making wrong answers loud:

- **The self-test suite** runs before anything expensive, in both run scripts and in
  the doctor. Its critical tier also gates every code update the phone pulls:
  new code that fails it is rolled back before the run uses it. No network, no dependencies, and they never touch real data.
- **Two severity tiers.** *Critical* failures (wrong arithmetic, broken
  delivery) stop the run and publish nothing. *Advisory* failures (setup,
  hygiene) never block a report — they ride along into the Telegram message
  under 🔧 SYSTEM HEALTH with the actual fix. A test may only be critical if
  it depends on code and config alone, and that rule is itself enforced by a
  test that reads the source of every critical test.
- **Fail closed on unknowns.** No ATR means no idea. No valid JSON from the
  model means the next model in the fallback chain, then a hard stop.
- **Delivery failures exit non-zero** and print the API response, so a run
  can never claim success while the message silently vanished.
- **State syncs only after every step succeeds**, so a failed run never
  commits half-written history.

## Data and state

| Location              | Contents                                    | Backed up                                      |
|-----------------------|---------------------------------------------|------------------------------------------------|
| `data/calls.db`       | Call log and evaluations — the track record | Yes, plain-text SQL dump (git can diff it)     |
| `data/portfolio.db`   | Transaction ledger and cash ledger          | Yes, AES-256 encrypted                         |
| `data/compliance.db`  | Daily foreign-asset snapshots, LRS log      | Yes, encrypted — peak values are irreplaceable |
| `data/lessons.md`     | Post-mortem lessons, max 10 active          | Yes                                            |
| `data/universe_*.csv` | Screening universes                         | No — regenerable                               |
| `data/prices.db`      | Daily price history, one year per ticker    | No — regenerable, delete freely                |
| `data/flows.json`     | FII/DII history, last 20 days               | No — rebuilds by waiting                       |
| `out/*`               | Reports, logs, JSON handoffs                | No — regenerable                               |
| `.env`                | Bot token, passphrase                       | **Never** — gitignored by design               |

Positions are always *derived* from the append-only transaction ledger using
FIFO, never stored. This means history cannot drift, a mistyped trade can be
deleted cleanly, and tax lots are always consistent with what you actually
entered.

## What was tried and rejected

- **Backtesting.** The edge depends on news read at decision time; any
  historical reconstruction leaks future information. An encouraging but
  meaningless number is worse than no number.
- **More data sources.** The constraint is judgement quality, not data volume.
  World news was added in v3.19 only because Python filters it to a
  capped list of stories before the analyst sees any of it.
- **Scrapling (v3.19).** Its base package is only an HTML parser; even its
  plain HTTP fetcher sits in the `fetchers` extra, which installs
  Playwright, a patched stealth browser and browser fingerprinting. That is
  heavy for the phone and the stealth part is exactly what this project will
  not use, and every source here is CSV, JSON, XML or RSS, which needs no
  HTML parser. `requests` stays, behind `fetch.py`, so it can be swapped.
- **Automatic execution.** At a 41% hit rate, nothing here has earned the
  right to place an order.
- **Enforcing the portfolio cap by censoring ideas.** Tried, reverted. The
  owner asked for full information with honest flags instead, which is the
  better trade: an advisory flag plus a swap suggestion beats a silently
  shortened list.

---

[← Back to README](../README.md) · [Complete setup →](setup.md)
