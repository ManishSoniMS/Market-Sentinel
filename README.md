# Market Sentinel

A ₹0/month market research pipeline that runs on an old Android phone. Twice
a weekday it screens Indian equities, US stocks and crypto majors, has Claude
do the research — news, sentiment, rumours, valuation, fundamentals — then
does all the money arithmetic in Python and sends decision-ready ideas to
Telegram. Every Sunday it grades its own past calls against NIFTY 50, S&P 500
and Bitcoin.

**You make and execute every decision manually.** Nothing here places an
order.

```
07:15 IST  →  India pre-open briefing     (NSE opens 09:15)
17:30 IST  →  US pre-open briefing        (NYSE opens 19:00 — 18:30/20:00 in winter)
09:00 Sun  →  scorecard + week ahead + one deep dive
```

The core design rule, which everything else follows from:

> **The model researches and judges. Python computes and enforces.**

Every rupee figure, every safety gate and every tax calculation is
deterministic code with tests behind it. A prompt cannot be trusted to do
arithmetic, and a validator cannot be argued with.

---

## Documentation

**Start here**

| Guide                                    | What it covers                                                                                                                                           |
|------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| **[How it works](docs/how-it-works.md)** | The whole system in plain English first, then the technical detail — architecture, every script, the decision gates, and why each design choice was made |
| **[Complete setup](docs/setup.md)**      | Phone → Linux → Claude Code → Telegram → scheduled, start to finish                                                                                      |

**Running it**

| Guide                                      | What it covers                                                                                               |
|--------------------------------------------|--------------------------------------------------------------------------------------------------------------|
| **[Indian market run](docs/run-india.md)** | Test run and daily operation of the 07:15 India briefing                                                     |
| **[US market run](docs/run-us.md)**        | Test run, the 17:30/18:30 timing, and why daylight saving needs two cron slots                               |
| **[Reading the reports](docs/reports.md)** | What every block on your phone means — ideas, holdings, the no-trade funnel, IPO cards, the weekly scorecard |

**Your money**

| Guide                                                      | What it covers                                                                                        |
|------------------------------------------------------------|-------------------------------------------------------------------------------------------------------|
| **[Sentinel Terminal](docs/terminal.md)**                  | Short Telegram codes (`/des`, `/fa`, `/rv`, `/gp`, `/wei`, ...) that answer in seconds from local data, with an example reply for each |
| **[Portfolio, wallet and tax](docs/portfolio-and-tax.md)** | Registering trades over Telegram, the cash wallet, and the fee/tax engine that makes every figure net |
| **[International investing](docs/international.md)**       | Cheapest route to global equity, the India-listed ETF premium trap, LRS, and Schedule FA compliance   |

**Keeping it alive**

| Guide                                                    | What it covers                                                                                            |
|----------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| **[Sentinel Desk (local GUI)](docs/gui.md)**             | The local server and API: starting it, the token, reader and writer, jobs; screens not built yet |
| **[GUI design rules](docs/gui-design.md)**               | The rules the screens will follow |
| **[Operations and troubleshooting](docs/operations.md)** | The doctor, the Android failures that actually happen, encrypted state backup, and what a failed run does |
| **[Every command in one place](docs/commands.md)**       | One page listing every Telegram, terminal and shell command, with the guide that explains each            |
| **[Command and config reference](docs/reference.md)**    | Every command, every file, every config key, and a glossary                                               |
| **[Hardening roadmap](HARDENING.md)**                    | What is still wrong, ranked, and what to fix next                                                         |

---

## Five-minute quickstart

Already set up and just want to see it work?

```bash
cd ~/market-sentinel
python3 tests/run_tests.py       # the self-test suite, ~2 seconds. Must be green.
bash scripts/doctor.sh           # checks every requirement, prints exact fixes
bash scripts/run_daily.sh --force   # India briefing now, ignoring the calendar
bash scripts/run_us.sh --force      # US briefing now, ignoring the clock
```

Setting up from scratch takes about 90 minutes: **[Complete setup](docs/setup.md)**.

---

## Honest status

This section is deliberately first-person and unflattering, because the
numbers matter more than the engineering.

**The engineering is sound.** 83 automated tests cover the fee and tax
arithmetic, FIFO lot matching, the safety gates, the message renderer and the
calendar logic. Both run scripts self-test before spending anything. Failures
announce themselves instead of producing plausible wrong numbers.

**The predictions are not yet good enough to allocate real money against.**

| Measure                         | Value                |
|---------------------------------|----------------------|
| All-time hit rate               | 41.2%                |
| All-time average R              | +0.02                |
| Calls closing red on day one    | 69.3% (chance ≈ 50%) |
| Average worst drawdown per call | −11.66%              |

That last row is the open problem: entry timing, not thesis quality. It is
diagnosed but deliberately **not** fixed, because the fix changes what the
system recommends and that is the owner's call.
[HARDENING.md](HARDENING.md) ranks it against everything else outstanding.

Read that file before increasing position size.

---

## Honest limits

- **This is decision support, not SEBI-registered investment advice.** Signals
  will be wrong regularly; the stop-loss and the scorecard exist precisely
  because of that. Never allocate money you cannot afford to see drawn down.
- **Free data can lag or gap.** Yahoo, CoinGecko and RSS feeds fail sometimes.
  The pipeline degrades gracefully and says when it is blind, but garbage-in
  days happen.
- **The tax engine is defensible, not authoritative.** It implements the rates
  in `config.yaml` and the set-off rules of the Act as of FY 2026-27. Rates
  change every Budget, commodity-fund treatment has changed recently, and your
  slab is yours. Verify with a CA before filing.
- **The Termux + proot Claude Code setup is community-supported**, not
  official. A CLI update may occasionally need a re-install (~10 minutes).
- **Groww's US catalogue is limited.** US ideas are routed to INDmoney for
  that reason.

---

## Repository layout

```
market-sentinel/
├── README.md              you are here
├── HARDENING.md           what is still wrong, ranked
├── CLAUDE.md              instructions the headless analyst reads
├── config.yaml            every rate, cap, threshold and gate
├── docs/                  the guides linked above
├── scripts/               the pipeline (see docs/reference.md for the map)
├── tests/run_tests.py     self-tests, no dependencies, no network
├── data/                  SQLite ledgers, universes, lessons
└── out/                   generated reports, logs, JSON handoffs
```

Licence: personal project, no warranty. If you fork it, re-verify every tax
rate against current law before trusting a single figure.
