[← Back to README](../README.md)

# Sentinel Terminal

Short Telegram codes that answer from data the pipeline already holds. Type
`/des RELIANCE` and get a dense reply in seconds. Python answers every
command except the optional `/ask`; none of them calls Claude, so they cost
no Pro usage.

- [How it answers](#how-it-answers)
- [The commands](#the-commands)
- [`/ask`: the one command that uses Claude](#ask-the-one-command-that-uses-claude)
- [Answering in seconds: `listen`](#answering-in-seconds-listen)
- [What this is not](#what-this-is-not)

## How it answers

- **Cache first.** Replies come from `out/*.json`, the lifecycle dossiers
  and `out/price_cache.json` (a year of close and volume for every screened
  name, written by the morning screen from the download it already makes).
  The network is used only on a cache miss: one price history or one
  dividend history, with a 10-second timeout. A reply that used it says
  `fetched now (cache miss)`.
- **Every reply ends with `as of <time> · <source>`**, so you can see how old
  the numbers are.
- **Unknown ticker** returns the three closest symbols in the universe.
  A bare symbol works: `RELIANCE` finds `RELIANCE.NS`.
- **Facts only.** No buy or sell wording; a self-test scans every reply for
  it. Each reply fits one Telegram message.
- **Read-only.** None of these commands writes your ledger.

## The commands

Examples are real replies, shortened to the lines that matter. Tables are
sent in a monospace block.

### `/des TICKER` description

```
HDFCBANK.NS · HDFC Bank Limited
Financial Services · Banks - Regional
Price ₹870.00 (close 2026-11-26)
52-week range ₹680.20 – ₹993.08 (closing prices)
Market cap ₹13.08 lakh cr
P/E 18.5 · P/B 2.1 · dividend yield 1.59%
Next results 2027-01-16
Your holding: 5 @ ₹839.65 · +0.8% (107d held)
as of 2026-11-25 10:59 · lifecycle dossier + price cache
```

### `/fa TICKER` financials

Annual revenue, net income, margins and operating cash flow (when the dossier
has it), then ROE, debt/equity and the durability score with its components.
EBITDA is not in the dossier, so operating margin is shown and the reply says
so.

```
HDFCBANK.NS financials (₹ cr, annual)
              Mar23    Mar24    Mar25    Mar26
Revenue     120,538  198,693  237,151  249,562
Net inc      49,545   62,266   67,351   70,479
Net mgn %      41.1     31.3     28.4     28.2
ROE 11.0% · D/E n/a · revenue CAGR 27.4% · profit CAGR 12.5%
Durability 71/100 (durable)
as of 2026-11-25 10:59 · lifecycle dossier
```

### `/rv TICKER` relative value

Same-industry names in the universe (same currency), cheapest P/E first,
with your ticker marked `>`. If there is no other name in the industry, it
says so rather than widening the group.

```
HDFCBANK.NS vs same-industry names · Banks - Regional
               P/E   P/B  ROE%   Gr%
 AXISBANK     14.5   1.9    14   n/a
>HDFCBANK     18.5   2.1    11    12
 AUBANK       23.7   3.4    16    23
Cheapest-to-dearest P/E rank: 2 of 3. Gr% = profit CAGR, else revenue CAGR.
```

### `/gp TICKER [3m|6m|1y]` price chart

Sends a small image (at most 200 KB) with the close and the 20, 50 and 200-day
averages, with the nearest swing support and resistance drawn as dotted
lines. The caption repeats the levels. Without matplotlib it replies with the
text only:

```
HDFCBANK.NS 6m · close ₹870.00 (2026-11-26)
Range ₹680.20 – ₹870.00
Averages: 20DMA ₹781.71 · 50DMA ₹741.08 · 200DMA ₹772.32
Nearest support ₹735.40 · resistance none in window
chart unavailable (matplotlib missing); levels above
```

Install it on the phone with `apt install python3-matplotlib` in proot Ubuntu
(see [setup](setup.md#part-6--schedule-it)).

### `/hp TICKER` last 10 sessions

```
HDFCBANK.NS last 10 sessions (₹)
date            close   chg% vol x20d
2026-11-25     846.20  +3.47     1.18
2026-11-26     870.00  +2.81     1.09
```

### `/eqs [preset]` screens

| Preset       | What it lists                                                                     | Source                 |
|--------------|-----------------------------------------------------------------------------------|------------------------|
| `value`      | The names that passed the value screen, with durability, after-tax upside and P/E | `out/value.json`       |
| `quality`    | Durability and ROE above the `value.*` thresholds                                 | lifecycle dossiers     |
| `momentum`   | Top trade scores in today's shortlist                                             | `out/shortlist.json`   |
| `dividend`   | Highest dividend yields (above 15% dropped as data noise)                         | lifecycle dossiers     |
| `near52wlow` | Closest to the 52-week closing low                                                | `out/price_cache.json` |
| `results`    | Companies that reported with their price reaction, and results due within 7 days  | `out/earnings.json`    |

`value` is the output of `value.py`, not a second screen, and `results` is
`earnings.json`; a self-test pins both. `/eqs` alone lists the presets.

```
/eqs value
Passed the value screen (durability, own-history valuation, after-tax upside). Screen result, not a verdict.
             dur  upside%   P/E
BLS           91      176  12.1
APLAPOLLO     93       31  31.2
as of 2026-11-26 · value.json
```

### `/wei` world

Indices, USD/INR, gold, silver, crude, BTC and the regime state for India and
the US with breadth.

```
World
                    last    1d%    1w%
NIFTY 50        25,938.8   0.46   2.82
S&P 500          7,182.8  -0.25  -1.92
                     USD    1d%    1m%
Gold            3,594.10   1.65 -11.29
USD/INR           92.555
INDIA regime: BULLISH · NIFTY above rising 50DMA · breadth 61%
US regime: RECOVERY · S&P 500 recovering: breadth crossed above 50% within 15 sessions · breadth 58%
as of 2026-11-26 · market_context.json
```

### `/most` movers

Top five gainers and losers and the volume spikes (1.5 times the 20-day
average or more), per market, from the last morning scan.

```
INDIA (412 names)
gainers       chg%  losers        chg%
HDFCBANK     +2.81  KEC          -3.10
as of 2026-11-26 07:20 · price cache
```

### `/eco` calendar

The Sunday week-ahead calendar (holdings marked) plus results due within
seven days.

```
This week
• Mon Nov 30: India Q2 FY27 GDP; estimates 7.35% (FinMin) to 7.8% (SBI)
• Fri Dec 4: RBI MPC decision (meets Dec 2-4) (holding)
Results due
MRVL        2026-12-01  after_close
as of 2026-11-25 · week_ahead.json + earnings.json
```

### `/ern TICKER` results

Growth and the computed stance from the latest report, and the measured
price reaction from `earnings.json`.

```
KEC.NS results
Quarter Q2 FY27: revenue +12.0% · operating profit +10.0% · PAT +15.0%
Stance (computed): WATCH
Announced 2026-11-24 18:00 (after_close). Reaction +1.7% (-0.3% vs index), volume 0.3x average
as of 2026-11-25 · earnings.json + report.json
```

### `/n TICKER` headlines

Searches the headlines the morning run already fetched (no new request).

```
HDFCBANK.NS headlines (cached feeds)
• Sensex Opens Flat, Nifty Slips as IT Stocks Lead Early Gains - HDFC Sky (...)
as of 2026-11-26 · market_context.json headlines
```

### `/port` portfolio analytics

From `out/risk.json`: volatility, VaR, risk contribution against weight,
factor share of risk and the stress scenarios.

```
Portfolio · value ₹23,293 · 6 positions
Volatility 25.7% a year · VaR 95% 1-day -2.54% (₹593) · 99% -4.19%
Effective bets 4.2 · diversification 1.60× · worst day (1y) -7.18%
             weight%  risk%  vol%
ADANIENSOL      31.4   35.1    41
Factor share of risk: india_beta 57% · silver 27% · crude 7% · usdinr 4%
Oil shock (+15%)             -2.4%     -565
as of 2026-11-25 · risk.json
```

### `/dvd TICKER` dividends

Yield from the dossier; history from yfinance on a cache miss, then kept for
seven days in `out/dividends_cache.json`.

```
HDFCBANK.NS dividends · yield 1.59% (dossier)
Paid in the last 12 months: ₹13.00 per share
2026-06-19       13.00
2025-07-25        2.50
as of 2026-11-26 12:16 · dividend cache / yfinance
```

## `/ask`: the one command that uses Claude

`/ask TICKER question` runs one short headless Claude call with the cheapest
model, `--max-turns 6`, and only `Read` and `WebSearch`. It answers in 120
words or fewer with sources, and says it used Pro usage.

| Config key                 | Default | Meaning                                |
|----------------------------|---------|----------------------------------------|
| `terminal.ask_enabled`     | `false` | Off until you turn it on               |
| `terminal.ask_model`       | `haiku` | The cheapest model                     |
| `terminal.ask_daily_limit` | `5`     | Calls per day, counted before the call |

The call runs with `MS_HEADLESS=1`, so [CLAUDE.md](../CLAUDE.md) Part A
applies, and `ANTHROPIC_API_KEY` is removed from its environment (the
subscription must never become metered billing).

## Answering in seconds: `listen`

`portfolio.py poll` reads Telegram every 15 minutes, so a command could wait
that long. `python3 scripts/portfolio.py listen` keeps one idle connection to
Telegram (long poll, 50 seconds) and answers as messages arrive. It runs only
inside `terminal.listen_hours` (default `07:00-23:30` IST) and then exits.
Start-up from cron and Termux:Boot is in [setup](setup.md#part-6--schedule-it);
the lock it shares with `poll`, and troubleshooting, are in
[operations](operations.md#the-telegram-listener-and-its-lock).

## Asking NSE's MCP servers in your own chats

Separate from the pipeline: NSE publishes two MCP servers, and you can add
them as custom connectors in claude.ai (Settings, Connectors, Add custom
connector, Pro plan) with the URLs `https://mcp.nseindia.in/bhavcopy/cm/mcp`
and `https://mcp.nseindia.in/cmmkt/mcp`, then ask ad-hoc questions in a chat
("how did the market do today", "compare TCS and INFY"). That is your own
conversation. The pipeline never uses your connectors: its numbers come from
Python only, which calls the same servers itself (see
[sources.md](sources.md)). NSE's terms limit the data to informational use.

## What this is not

It does not decompile, imitate or use any Bloomberg software, and it has no
paid data source. A terminal's value is its licensed data feed; this answers
from free data the project already collects, so it has the same gaps as that
data (no EBITDA line, closing-price based ranges, a universe of the screened
names).
