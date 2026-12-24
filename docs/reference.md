[← Back to README](../README.md)

# Command and config reference

- [Command index](#command-index) (one-page summary with guide links: [commands.md](commands.md))
- [File map](#file-map)
- [config.yaml](#configyaml)
- [Generated files in out/](#generated-files-in-out)
- [Glossary](#glossary)

---

## Command index

### Run the pipeline

```bash
bash scripts/run_daily.sh              # India pre-open (07:15 IST)
bash scripts/run_daily.sh --force      # ignore the NSE calendar
bash scripts/run_us.sh                 # US pre-open (gate decides)
bash scripts/run_us.sh --force         # ignore the clock and calendar
bash scripts/run_weekly.sh             # scorecard + week ahead, safe any day
python3 scripts/archive_reports.py     # snapshot today's reports for the GUI (every run does this)
```

### Sentinel Desk (local GUI)

See [gui.md](gui.md) for the screens, the [job costs](gui.md#jobs-and-what-each-costs)
and [Settings](gui.md#settings).

```bash
bash scripts/gui.sh                            # start the server (opens the browser on the Mac)
python3 scripts/gui_server.py serve --port N   # start it on another port; --open opens the browser
python3 scripts/gui_server.py token            # the running server's token
python3 scripts/gui_server.py routes           # every API route
```

Every run script first pulls verified code (see
[operations: Self-update](operations.md#self-update)):

```bash
bash scripts/self_update.sh --dry-run        # print what the next run would do: no lock, merge, tests or writes (it does fetch)
bash scripts/self_update.sh --run-pid PID    # run scripts only: take the run lock, pull, verify, roll back
python3 scripts/self_update.py --release --run-pid PID   # drop the run lock if PID holds it
```

### Resource use

```bash
python3 scripts/usage.py show                # last 10 runs: wall time, Claude turns, tokens, output measures, and the 5 slowest stages per run kind
python3 scripts/usage.py line                # the weekly review's one-line summary
python3 scripts/usage.py turns india         # the --max-turns the next run will use (config ceiling, p90 x 1.25 once enough runs)
python3 scripts/usage.py begin india         # run scripts only: open a run record
python3 scripts/usage.py stage NAME RC SECS  # run scripts only: record one stage
python3 scripts/usage.py claude MODEL FILE N # run scripts only: record one `claude -p --output-format json` call
python3 scripts/usage.py end india ok        # run scripts only: append the run to out/usage.jsonl
python3 scripts/usage.py netbytes            # network bytes since boot (Linux/Android only)
python3 scripts/prices.py status             # rows, tickers and newest date in data/prices.db
python3 scripts/prices.py show TICKER        # cached tail of one ticker
python3 scripts/pregate.py [india|us|both]   # candidates no setup could pass -> out/pre_gate.json
python3 scripts/brief.py build india         # write out/analyst_brief.json
python3 scripts/brief.py lite india          # same, then exit 0 when it is a quiet day (lite run)
python3 scripts/research.py prune            # delete expired and malformed research notes
python3 scripts/research.py list             # cached notes and their age
bash scripts/ab_check.sh [OLD_REF]           # old vs new pipeline on the same day, deterministic parts
python3 scripts/screener.py --markets india  # screen one market only (india, us, or india,us)
```

### Check health

```bash
python3 tests/run_tests.py             # the self-test suite, a few seconds
python3 tests/run_tests.py plan        # only matching tests
python3 tests/run_tests.py -v          # show passes too
python3 tests/run_tests.py --profile   # also list the slowest tests
python3 tests/run_tests.py --critical-only   # skip advisory tests (what self_update.py runs)
python3 scripts/config_loader.py get model   # one config value, config.local.yaml applied
python3 scripts/config_loader.py local-keys  # keys your config.local.yaml overrides (never values)
bash scripts/doctor.sh                 # every requirement + exact fixes
python3 scripts/docs_check.py          # docs drift: links, config keys, commands
bash scripts/install_hooks.sh          # optional pre-commit hook
```

### Calendars

```bash
python3 scripts/market_calendar.py status    # NSE/NYSE open today?
python3 scripts/market_calendar.py gate      # exit 3 if NSE closed
python3 scripts/market_calendar.py us        # next 10 US sessions in IST
python3 scripts/market_calendar.py us_gate   # would this moment run?
```

### Portfolio and money

```bash
python3 scripts/portfolio.py show            # open positions in the terminal
python3 scripts/portfolio.py poll            # read Telegram commands
python3 scripts/portfolio.py listen          # long-poll Telegram, answer within seconds (inside terminal.listen_hours)
python3 scripts/terminal.py des RELIANCE     # any terminal command from a shell: des fa rv gp hp eqs wei most eco ern n port dvd
python3 scripts/pricecache.py show TICKER    # print the cached tail of a price history
python3 scripts/portfolio.py check           # full ledger diagnostic
python3 scripts/portfolio.py export          # → out/portfolio.json
python3 scripts/portfolio.py list [n|trades|cash|ipo|voided]
python3 scripts/portfolio.py delete T12      # preview only
python3 scripts/portfolio.py delete T12 --yes  # void (writer device only)
python3 scripts/portfolio.py restore T12     # un-void (writer device only)
python3 scripts/portfolio.py help            # Telegram + terminal command lists
python3 scripts/portfolio.py set-menu        # push the "/" command menu to Telegram

python3 scripts/plan.py buy  RELIANCE.NS 10000
python3 scripts/plan.py sell RELIANCE.NS 18 1650
python3 scripts/plan.py buy  AAPL 10000 200 usd
python3 scripts/plan.py taxbook              # this FY
python3 scripts/plan.py taxbook 2025-26      # a specific FY
python3 scripts/plan.py capital              # write out/capital.json: the one planning-capital number

python3 scripts/costs.py table               # round-trip cost by ticket size
```

### Research and analytics

```bash
python3 scripts/screener.py                  # the quant screen
python3 scripts/screener.py --force          # rescan even if today's exists

python3 scripts/earnings.py scan            # who reported lately + measured price reaction -> out/earnings.json
python3 scripts/earnings.py show            # print it (run scan first)
python3 scripts/earnings.py enrich          # growth %, stance, held-company coverage (after costs.py enrich)
python3 scripts/lifecycle.py build           # dossiers for today's assets
python3 scripts/lifecycle.py show            # ranked durability table
python3 scripts/lifecycle.py one INFY.NS     # full dossier for one asset
python3 scripts/lifecycle.py universe [N]    # Sunday: dossiers for the whole India universe (7-day cache, resumable)
python3 scripts/value.py                     # value screen -> out/value.json (then prints the candidates)
python3 scripts/value.py show                # print out/value.json
python3 scripts/lessons.py check             # are lessons dated, scoped to a regime state, and fresh? (never edits the file)

python3 scripts/news.py [india|us|weekly]    # world + market news -> out/news.json (stories, channels, holdings, GDELT, events ahead)
python3 scripts/official.py run              # official exchange data the fetch policy allows, plus NSE's MCP stage -> out/official.json
python3 scripts/nse_mcp.py tools             # list both NSE MCP servers' tools -> out/nse_mcp_tools.json
python3 scripts/nse_mcp.py call SERVER TOOL JSON   # one tool call (cached for the day; --fresh skips the cache)
python3 scripts/nse_mcp.py status            # reachable? calls used, cache hits
python3 scripts/chart.py [TICKER]            # chart features of one ticker, or every watched name -> out/charts.json
python3 scripts/official.py status           # each official source: allowed or not, and why
python3 scripts/fetch.py check URL           # would the fetch policy fetch this URL, and why (no request made)

python3 scripts/risk.py analyse              # factor, VaR, stress tests
python3 scripts/attribution.py report        # follow-through, MAE, P&L split
python3 scripts/attribution.py diagnose      # why the portfolio is at a loss: market vs picks, per holding
python3 scripts/scorecard.py                 # weekly performance
python3 scripts/intl.py routes 50000         # cheapest global route
python3 scripts/intl.py premium              # ETF premium vs NAV
python3 scripts/ipo.py docs                  # download each live issue's RHP, find its sections
python3 scripts/ipo.py docs --late           # second chance for issues the analyst named (ipo_docs_late stage)
python3 scripts/ipo_doc.py diagnose "NAME"   # every step of one lookup; add --fetch to download
python3 scripts/ipo.py enrich             # check analyst facts against the RHP, then the IPO block
python3 scripts/ipo.py check                 # IPO budget, wallet, open applications
python3 scripts/ipo.py calendar              # no direct feed: says why, writes an empty out/ipo_raw.json
```

### IPO Telegram commands

Full command list: [portfolio-and-tax.md](portfolio-and-tax.md#every-telegram-command).

```
/ipo                               list open applications
/ipo applied <NAME> <AMOUNT>       record an application (blocks the budget)
/ipo released <NAME>               funds unblocked (not allotted, or refunded)
/ipo allotted <NAME> <QTY> <PRICE> allotted: closes it AND registers a /buy [ipo]
/ipo doc <NAME> <URL>              supply the offer document (RHP PDF, or the SEBI page that
                                   frames it) when it cannot be found; used on the next run
/ipo why <NAME>                    each step of the document lookup for that name
```

Trades, cash and prices (full detail in the
[command table](portfolio-and-tax.md#every-telegram-command)):

```
/buy TICKER QTY PRICE [purpose] [date]   register a purchase
/sell TICKER QTY PRICE [date]            register a sale (FIFO matched)
/holdings                                positions, P&L, tax timing
/wallet                                  cash balance and this FY's tax position
/deposit AMOUNT [usd]                    add cash to the wallet
/withdraw AMOUNT [usd]                   record a withdrawal
/fx [RATE|off]                           USD/INR rate used for US trades
/diagnose                                why is my portfolio at a loss? market part vs pick part
/card TICKER                             full idea card from today's report (NOT ENDORSED if it was YOUR CALL)
/alias TICKER YAHOOSYM                   fix a broken price feed
/price TICKER VALUE                      manual price when no feed exists
```

The Sentinel Terminal commands answer from local caches with no Claude call
(full guide and example replies: [terminal.md](terminal.md)):

```
/des TICKER                              description: price, 52-week range, P/E, results date, your holding
/fa TICKER                               4-5 year financials table and durability score
/rv TICKER                               same-industry peers ranked by P/E, P/B, ROE, growth
/gp TICKER [3m|6m|1y]                    price chart with 20/50/200-day averages and levels
/hp TICKER                               last 10 sessions: close, change, volume vs average
/eqs [value|quality|momentum|dividend|near52wlow|results]   screens over the universe
/wei                                     world indices, FX, commodities, BTC, regimes
/most                                    top gainers, losers and volume spikes
/eco                                     this week's economic and results calendar
/ern TICKER                              last results, reaction, computed stance
/n TICKER                                cached headlines mentioning the company
/port                                    risk contribution vs weight, VaR, stress tests
/dvd TICKER                              dividend history and yield
/ask TICKER question                     one short Claude answer (off by default, Pro usage, capped daily)
```

`/list`, `/delete ID [confirm]`, `/restore ID`, `/undo` and `/help [command|cli]`
cover all three ledgers (`T` trade, `C` cash, `I` IPO application); deletes are
soft. Run `portfolio.py set-menu` once, and again whenever commands change, so
they appear when you type `/` in Telegram.

Open applications live in `data/ipo_applications.json`. `ipo` is now an
accepted purpose wherever `trade|invest|crypto` is.

### Calls and compliance

```bash
python3 scripts/tracker.py evaluate          # grade open calls vs real prices
python3 scripts/tracker.py export            # → out/open_calls.json
python3 scripts/tracker.py export_closed     # → out/closed_this_week.json
python3 scripts/tracker.py repair            # fix inconsistent rows
python3 scripts/tracker.py log               # ingest today's report

python3 scripts/compliance.py status         # FA obligations, LRS headroom
python3 scripts/compliance.py snapshot       # record today's peak values
python3 scripts/compliance.py report 2026    # Schedule FA figures
python3 scripts/compliance.py remit 50000 560 "INDmoney funding"
```

Add `--report report_us.json` to `costs.py enrich`, `plan.py enrich` or
`tracker.py log` to operate on the US report instead of the India one.

### Delivery and state

```bash
python3 scripts/send_telegram.py test        # prove delivery
python3 scripts/send_telegram.py daily       # send the India report
python3 scripts/send_telegram.py us          # send the US report
python3 scripts/send_telegram.py weekly      # send the weekly review
python3 scripts/send_telegram.py resend      # re-deliver the last report
python3 scripts/send_telegram.py alert "TEXT"   # one whole message (the self-update rollback alert)

bash scripts/sync.sh push                    # dump, encrypt, commit, push
bash scripts/sync.sh pull                    # fetch and rebuild databases
python3 scripts/state.py dump              # write the encrypted dumps
python3 scripts/state.py status              # what is dumped, when
python3 scripts/state.py restore --force     # overwrite local DBs from dumps
python3 scripts/state.py telegram            # mail yourself the dumps

python3 scripts/fetch_universe.py            # rebuild screening universes
bash cron/setup_cron.sh                       # install the schedule
```

---

## File map

```
market-sentinel/
├── README.md                  landing page
├── HARDENING.md               what is still wrong, ranked
├── CLAUDE.md                  Part A: analyst rules; Part B: development rules + docs contract
├── .claude/settings.json      Stop hook: docs must be in step before a session ends
├── CHANGELOG-v*.md            what changed, and which bug it fixed
├── config.yaml                every rate, cap, threshold and gate (tracked: no personal values)
├── config.local.yaml          YOUR values, deep-merged over config.yaml — gitignored
├── config.local.example.yaml  which keys belong in config.local.yaml, placeholders only
├── requirements.txt
├── gui/                       Sentinel Desk screens (React and TypeScript)
│   ├── src/                   ui/ components, shell/, screens/, lib/, styles/, test/
│   ├── dist/                  the committed build the server serves, with BUILD_HASH
│   ├── index.html             page template; the server puts the token in it
│   └── package.json, package-lock.json, vite.config.ts, tsconfig.json
├── calendar/
│   ├── nse_holidays.csv       NSE holidays, TRACKED (verify each January, commit)
│   └── global_events.yaml     FOMC, ECB, BoJ, RBI, US CPI and jobs dates, TRACKED (update each January)
├── .env                       secrets — gitignored, never synced
│
├── docs/
│   ├── how-it-works.md        plain English, then technical
│   ├── gui.md                 Sentinel Desk: screens, shortcuts, server, security, jobs
│   ├── gui-design.md          design rules for the GUI screens
│   ├── sources.md             each data source's terms, quoted, and why it is allowed or refused
│   ├── setup.md               complete setup
│   ├── run-india.md           the 07:15 India run
│   ├── run-us.md              the US evening run + DST
│   ├── reports.md             reading every report block
│   ├── portfolio-and-tax.md   ledger, wallet, fee/tax engine
│   ├── international.md       routes, premiums, LRS, Schedule FA
│   ├── operations.md          doctor, troubleshooting, state sync
│   └── reference.md           you are here
│
├── scripts/
│   ├── run_daily.sh           India orchestrator
│   ├── run_us.sh              US orchestrator
│   ├── run_weekly.sh          Sunday orchestrator
│   ├── doctor.sh              diagnostics
│   ├── sync.sh                state push/pull; never rebases onto a head that failed its self-tests
│   ├── self_update.sh         first step of every run: pull verified code (wrapper)
│   ├── self_update.py         the update decision: lock, role, clean tree, fetch, fast-forward or state-only rebase, verify, roll back
│   ├── lib_update.sh          sourced by the run scripts: `self_update_first`, restart on new code, lock release
│   ├── config_loader.py       the one config reader: config.yaml + config.local.yaml
│   ├── docs_check.py          docs drift detector (links, config keys, commands)
│   ├── install_hooks.sh       optional git pre-commit hook (docs + critical tests)
│   ├── hooks/docs_gate.sh     Claude Code Stop hook behind docs_check.py
│   ├── gui.sh                 start Sentinel Desk
│   ├── gui_server.py          loopback HTTP server: security, routes, static files
│   ├── gui_api.py             one function per endpoint; no HTTP inside
│   ├── gui_build_hash.mjs     writes gui/dist/BUILD_HASH after a frontend build
│   ├── archive_reports.py     daily report snapshots into out/archive/
│   │
│   ├── analyst_prompt_daily.md    the India research contract
│   ├── analyst_prompt_us.md       the US research contract
│   ├── analyst_prompt_weekly.md   the Sunday contract
│   │
│   ├── screener.py            quant screen + market context + regimes
│   ├── lifecycle.py           past/present/future dossiers; `universe` builds them for every name
│   ├── value.py               value screen, fair value, staged-buying plan, metals rebalance
│   ├── terminal.py            Sentinel Terminal: /des /fa /rv /gp /hp /eqs /wei /most /eco /ern /n /port /dvd /ask, cache first
│   ├── pricecache.py          out/price_cache.json: a year of close and volume per screened name
│   ├── prices.py              data/prices.db: the one price store; first run backfills a year, later runs fetch only new days, split/dividend guard; `frames()`/`last_close()` serve every other script, skipping names refreshed within `fresh_minutes`
│   ├── usage.py               per-stage and per-Claude-call usage log (out/usage.jsonl), `show`, the weekly line, --max-turns sizing
│   ├── lib_usage.sh           sourced by the run scripts: `stage`, `usage_begin`, `usage_claude`, `usage_end`
│   ├── pregate.py             drops shortlist names no setup could pass the gates at (out/pre_gate.json)
│   ├── brief.py               out/analyst_brief.json, and the lite-run decision
│   ├── research.py            per-ticker research notes (out/research_cache/), expiry and pruning
│   ├── ab_check.sh            old vs new pipeline on the same day, deterministic parts only
│   ├── lessons.py             parses data/lessons.md: dates, regime states, staleness
│   ├── earnings.py            fresh results, measured reaction, stances (out/earnings.json)
│   ├── news.py                world + market news: collect, deduplicate into stories, tag channels and holdings, score (out/news.json)
│   ├── fetch.py               the one door for automated collection: domain allowlist, robots.txt, politeness, stop on 403/429
│   ├── nse_mcp.py             minimal MCP client (streamable HTTP, JSON-RPC) for NSE's own servers; allowlist, call cap, daily cache, 403/429 stop
│   ├── nse_context.py         what the pipeline takes from NSE's MCP: official closes, corporate actions, breadth and NIFTY valuation, candidate history cross-check; the shadow breadth regime
│   ├── chart.py               deterministic chart analysis (ATR, trend, swing levels, breakout, squeeze, divergence, setup label) -> out/charts.json; shadow checks; plan images
│   ├── shadow_review.py       weekly review of the two shadow features (chart checks, breadth regime); report only
│   ├── official.py            official exchange data (filed results, shareholding, deals, daily price file, FII/DII) through fetch.py
│   ├── costs.py               cost models + the safety gates
│   ├── plan.py                fees, tax, FIFO, FX, cash ledger
│   ├── portfolio.py           Telegram intake + transaction ledger
│   ├── tracker.py             call log + daily evaluation
│   ├── scorecard.py           weekly performance + invariants
│   ├── attribution.py         follow-through, MAE, P&L split
│   ├── risk.py                factor, correlation, VaR, stress
│   ├── intl.py                global route costs + ETF premiums
│   ├── compliance.py          Schedule FA + LRS tracking
│   ├── ipo.py                 IPO affordability + expected value; `docs` and `enrich` drive ipo_doc.py
│   ├── ipo_doc.py             SEBI listing lookup, document fetch, section finder, quote check, units,
│   │                          verdict gate, `diagnose`
│   ├── market_calendar.py     NSE/NYSE calendars + the US slot gate
│   ├── send_telegram.py       rendering + chunked delivery
│   ├── state.py               database dumps + encryption
│   └── fetch_universe.py      rebuild screening universes
│
├── tests/run_tests.py         the self-tests, no deps, no network
├── cron/setup_cron.sh         schedule installer
│
├── data/
│   ├── calls.db               track record (synced, plain SQL)
│   ├── portfolio.db           transactions + cash (synced, encrypted)
│   ├── compliance.db          FA peak values (synced, encrypted)
│   ├── lessons.md             active lessons, max 10 (synced)
│   ├── funnel.jsonl           per-day funnel history
│   ├── gui_audit.jsonl        every write made through the GUI, last 2000 (gitignored)
│   ├── ipo_log.jsonl          IPO verdicts, fact sheets and checks for later review
│   ├── ipo_doc_urls.json      links from /ipo doc and the analyst's SEBI hints (gitignored with data/)
│   ├── nse_holidays.csv       optional device-local additions to calendar/nse_holidays.csv
│   ├── us_holidays.csv        optional — NYSE is computed from rules
│   ├── us_early_close.csv     optional — also computed
│   ├── universe_india.csv     regenerable
│   ├── universe_us.csv        regenerable
│   ├── device_role            writer | reader (gitignored); only a writer self-updates
│   ├── .run.lock              PID of the run in progress (self-update waits for it)
│   ├── .last_good_commit      the last code that passed the critical tests here
│   ├── .bad_commit            a remote head that failed them; not retried until a new push
│   └── .last_weekly           weekly catch-up marker
│
├── out/                       all generated, all regenerable
└── state/                     encrypted dumps for git sync
```

---

## config.yaml

Every tunable, grouped. Comments in the file itself are authoritative.

### Model

```yaml
model: "claude-fable-5"          # full model ID
model_fallbacks: "opus sonnet"   # tried in order if the primary fails
```

### Idea limits

```yaml
max_ideas: 3                 # per India run
min_ideas: 0                 # 0 = honest no-trade days allowed
max_crypto_ideas: 1
max_short_ideas: 2           # intraday only, bearish regimes only
max_open_positions: 10       # portfolio governor threshold
governor_mode: "advise"      # advise = full cards + swap suggestion
                             # enforce = silently truncate (not recommended)
max_hold_days:
  trade: 21                  # mechanical time exit
  trade_long: 40             # SHADOW only: pre_gate reports what a 40-day trade window
                             #   would open; not a section, never used for selection
  invest: 365
  short: 1
  crypto: 30
```

### Regime states

```yaml
regime:
  recovery_breadth_pct: 50         # share of the universe above its own 50DMA
  recovery_lookback: 15            # sessions in which breadth must have crossed up
  recovery_10d_return_pct: 5       # or the index's 10-session return
  recovery_alloc_multiplier: 0.75  # swing longs in RECOVERY are x this size
  patient_entry_x_atr_by_state:    # ATRs below price a long's zone must sit
    BEARISH: 0.5
    NEUTRAL: 0.5
    RECOVERY: 0.25
    BULLISH: 0.25
```

`screener.py` computes one state per market, in the order BEARISH, RECOVERY,
BULLISH, plus NEUTRAL, and writes `breadth_pct` and `recovery_triggers` into
`regimes.<market>` of `out/market_context.json`. RECOVERY overrides BEARISH
and NEUTRAL when the index is above its 20-day and 50-day averages while the
50-day average still falls, **or** breadth crossed above
`recovery_breadth_pct` within `recovery_lookback` sessions, **or** the index
rose more than `recovery_10d_return_pct` in 10 sessions.
`geometry.patient_entry_x_atr` stays as the fallback for a missing state. Each
call records the state it was published into (`calls.regime_state`), and the
weekly review reports day-one-red by state.

### Value

```yaml
terminal:
  ask_enabled: false            # /ask is the one command that spends Pro usage
  ask_model: "haiku"            # cheapest model, used only by /ask
  ask_daily_limit: 5            # /ask calls per day
  listen_hours: "07:00-23:30"   # IST window in which `portfolio.py listen` runs, then exits
```

`terminal.*` is explained in [terminal.md](terminal.md).

```yaml
value:
  enabled: true
  include_us: false             # US names are optional
  min_durability: 65            # lifecycle durability score
  min_roe_pct: 15
  max_de: 0.7                   # not applied to banks and NBFCs
  max_peg: 1.2
  min_below_52w_high_pct: 15    # needs this OR PEG below max_peg
  min_upside_pct: 20            # after-tax, to the fair-value midpoint
  max_own_median_pe: 200        # own 5-year median P/E above this is bad data (rule own_pe_implausible)
  min_eps_ratio_for_pe: 0.6     # own median leaves out years with EPS below this x the latest year
  min_pe_years: 3               # years left after that, or no own median and no fair value
  cyclical_sectors: ["Basic Materials", "Energy"]   # valued on average EPS of the years on file
  cyclical_industry_words: [metal, mining, aluminum, steel, copper, coal]   # industry matches, any sector
  max_plausible_upside_pct: 60  # after-tax upside above this goes to YOUR CALL, not the value book
  max_value_ideas: 2            # per run
  tranches: [0.4, 0.3, 0.3]
  tranche_drops_pct: [0, 5, 10]
  tranche_days: 30              # or this many days, whichever comes first
  max_per_name_pct: 15          # of planning capital
  max_total_pct: 40             # value positions + open tranches; flags only
  universe_cache_days: 7
  index_fund_expense_pct: 0.20  # NIFTY 50 index fund alternative
  target_alloc: {gold: 10, silver: 0}  # % of capital, for the rebalance line
  rebalance_band_pct: 5
```

### Your capital and the decision mode

```yaml
capital:
  investable_inr: 0      # ← YOU SET THIS: money you are willing to invest,
                         #   excluding emergency savings. 0 = not set.
  source: "auto"         # auto = investable_inr if set, else wallet + portfolio,
                         #        else portfolio value; config | wallet | portfolio force one
  reserve_pct: 0         # share of capital never suggested for use
decision_mode: "advise"  # advise = near-misses shown as YOUR CALL; strict = hidden
max_near_misses: 3       # lines in the YOUR CALL section
```

Set `investable_inr` and `reserve_pct` in the gitignored `config.local.yaml`
(see `config.local.example.yaml`), not here: config.yaml is tracked and pulled
onto the phone before every run.

`plan.effective_capital()` returns `capital_inr`, `source`, `invested_inr`,
`cash_inr`, `unallocated_inr` and is the only place capital is decided.
`unallocated_inr` is capital minus what is invested minus what already sits in
the wallet. The IPO and international `assumed_capital_inr` keys are a
last-resort fallback for when nothing at all can be computed.

### The geometry gate

```yaml
geometry:
  target_max_x_expected: 0.85   # target ≤ 0.85 × (ATR% × √hold_days)
  stop_min_x_atr: 1.8           # stop ≥ 1.8 × ATR%
  expected_move_window_cap: 90  # cap the √ window for invest ideas
  min_net_rr: 1.2               # minimum reward:risk after costs and tax
  patient_entry_enabled: true   # master switch for the patient-entry gate
  patient_entry_x_atr: 0.5      # longs: zone top <= price x (1 - 0.5 x ATR%)
  patient_entry_skip_invest: false  # true exempts invest ideas (untested)
```

The patient-entry gate (v3.8) drops a long whose entry zone sits within
`patient_entry_x_atr` ATRs of the current price, and mirrors for shorts. It
fails closed when ATR or `current_price` is missing. Unfilled ideas expire;
the weekly scorecard's "Expired untriggered" line is how that cost shows up.

### Fresh results and the post-earnings setup

```yaml
earnings:
  enabled: true
  lookback_sessions: 3         # a reporter stays "fresh" this many sessions
  min_reaction_atr: 1.0        # reaction-day return vs its index, in ATR units
  min_volume_multiple: 2.0     # reaction-day volume vs the 20-day average
  entry_window_sessions: [2, 10]  # sessions after the reaction; none on day 0/1
  allow_in_bearish: true       # the stock's OWN market regime applies
  bearish_alloc_multiplier: 0.5  # half size when that market is BEARISH
  max_ideas_per_day: 1
```

`earnings.py scan` unions NSE corporate announcements (needs only a browser
User-Agent), Google News headlines matched to universe company names, and the
Nasdaq earnings calendar for the US; BSE refuses scripts. If every source for
a market fails it is marked blind and the report says so. The `setup` column
in `data/calls.db` is `post_earnings` or `general` (old rows are `general`);
`ruleset_version` is not bumped for it.

### Measurement

```yaml
ruleset_version: "v2.9"      # bump ONLY when rules change what gets published
```

### Sizing

```yaml
max_alloc_pct_per_trade: 10
max_alloc_pct_per_invest: 15
min_ticket_inr: 3000
validity_days_trade: 5
validity_days_invest: 15
validity_days_crypto: 4
```

### Costs and tax

```yaml
costs:
  assumed_ticket_inr: 3000       # fallback only: the ticket is capital × the idea's alloc_pct
  liquid_fund_rate_pct: 6.5      # "or keep it" baseline on every card; update as yields move
  min_net_target_pct: 2.0
  india:
    brokerage_pct: 0.1
    brokerage_cap_inr: 20
    brokerage_min_inr: 5
    stt_delivery_pct: 0.1
    stamp_buy_pct: 0.015
    stamp_intraday_buy_pct: 0.003
    stt_intraday_sell_pct: 0.025
    exchange_txn_pct: 0.00297
    sebi_ipft_pct: 0.0002
    gst_pct: 18
    dp_sell_inr: 20
  crypto:
    exchange_fee_pct: 0.5        # ← your exchange's taker fee
    tds_sell_pct: 1.0            # Sec 194S
  us:
    fx_conversion_pct: 0.75
    platform_fee_pct: 0.2
  fx:
    usd_inr_fallback: 89.0       # used only when no live quote
    use_stored_rate: true
  non_equity_etfs:               # NOT equity-oriented: 730 days, no allowance
    - GOLDBEES.NS
    - SILVERBEES.NS
    - TATAGOLD.NS
    - TATSILV.NS
    # ...  a gold/silver ETF missing here is taxed as equity: add every one you hold
  tax:
    stcg_equity_pct: 20.8        # Sec 111A
    ltcg_equity_pct: 13.0        # Sec 112A (₹1.25L/yr exempt)
    crypto_pct: 31.2             # flat, no set-off
    nonequity_etf_short_pct: 31.2  # ← SET TO YOUR SLAB
    nonequity_etf_long_pct: 12.5
    intraday_slab_pct: 31.2        # ← SET TO YOUR SLAB
```

> Two of those depend on **your** income: the slab rates. Set them correctly
> or every short-term figure is wrong for you. Set them in `config.local.yaml`
> (`costs.tax.nonequity_etf_short_pct`, `costs.tax.intraday_slab_pct`), and
> your broker's figures under `intl.broker`, so they never reach GitHub.

### International

```yaml
intl:
  enabled: true
  planned_allocation_pct: 15
  max_acceptable_premium_pct: 2.0   # refuse India-listed global ETFs above this
  broker:
    brokerage_pct: 0.25             # ← VERIFY in INDmoney; some report $0
    fx_markup_pct: 1.0              # ← VERIFY; the dominant cost
    wire_fee_inr: 0
    fractional_shares: true         # any rupee amount is investable
    min_investment_inr: 100
    brokerage_cap_usd: 35
    withdrawal_fee_usd: 0           # custodian wire fee may still apply
  min_test_amount: 2000             # smallest first LRS remittance worth testing
  rates:                            # route-cost inputs
    etf_expense_ratio_pct: 0.6
    observed_etf_premium_pct: 18.0
    fof_expense_ratio_pct: 1.0
    fof_min_sip_inr: 100
    swift_fee_inr: 1000             # legacy bank-wire path
    tcs_pct: 2.0                    # creditable in the ITR
    tcs_threshold_inr: 1000000
    us_etf_expense_ratio_pct: 0.05
    lrs_sensible_min_inr: 50000     # legacy wire path only
    gift_min_inr: 430000
    gift_expense_pct: 0.5
  compliance:                       # Schedule FA / LRS
    schedule_fa_required: true
    itr_due_date: "2027-07-31"
    remind_from_date: "2027-04-01"
    lrs_annual_limit_usd: 250000
  max_acceptable_premium_pct: 2.0   # ETF premium above this is dropped
  block_unknown_premium: true       # v3.9: unmeasurable premium is dropped too
  etf_watchlist: ...                # {ticker, name, nav_name}: NAV premium tracked;
                                    # nav_name must appear in AMFI's NAVAll.txt
```

### IPO

```yaml
ipo:
  enabled: true
  budget_mode: "absolute"       # "absolute" = max_application_inr; "percent" = old rule
  max_application_inr: 20000    # most you will commit to ONE IPO
  max_position_pct: 25          # percent mode: cap on one lot; absolute mode: info only
  require_wallet_cash: true     # lot must fit the INR wallet (skipped until /deposit)
  max_concurrent_applications: 1  # ASBA blocks cash for days
  blocked_days: 7               # /ipo applied assumes cash is held this long
  listing_window_trading_days: 10 # 'ipo' holdings get a listing-day decision
  assumed_capital_inr: 25000    # last-resort fallback (see "Your capital")
  min_days_before_close: 1
  analyse_sme: false            # SME lots are ~₹1.2L, out of range
  rhp_lookback_days: 21         # SEBI RHP rows newer than this are treated as live issues
  max_docs_per_run: 6           # new offer documents per morning (the rest wait a day)
  sebi_listing_pages: 4         # most listing pages (25 rows each) read to cover the lookback
  late_fetch_max: 3             # documents fetched after the analyst, per run
  late_fetch_seconds: 240       # total time for those (no new download starts after it)
  pre_ipo_markup_flag_pct: 25   # shares issued in the last 12 months this far below
                                # the upper band are flagged on the card
  use_gmp_as_sentiment_only: true
```

### Resource use

```yaml
screener:
  markets: [india, us]         # default for manual and weekly runs; the morning
                               #   run passes --markets india, the evening run --markets us
price_cache:                   # data/prices.db, regenerable, never synced
  adjust_tolerance_pct: 0.1    # overlap close differing more than this = split/dividend: refetch the year
  max_age_days: 30             # a cache older than this is refetched in full
  fresh_minutes: 20            # a name refreshed this recently is served with no request, so
                               #   one run's stages share one download (MS_PRICE_FRESH_S overrides)
lifecycle:
  candidate_cache_days: 7      # dossier reuse for non-holdings; holdings keep 20h, fresh reporters rebuild
  workers: 4                   # dossiers fetched in parallel; a 429/block drops to 1 after a pause
  request_pause_s: 0.3         # polite pause per worker between dossiers
usage:
  max_turns: {india: 40, us: 35, weekly: 30}   # ceilings; never exceeded
  auto_turns: true             # tighten to p90 x 1.25 of logged runs ...
  auto_turns_min_runs: 5       # ... once this many good runs exist, and never while one hit the cap
pre_gate:
  enabled: true                # drop candidates no setup could pass, before the analyst sees them
brief:
  max_candidates: 0            # 0 = every shortlisted name; the brief trims fields, not names
research_cache_hours: 18       # reuse a per-ticker research note this fresh
research_cache_prune_days: 3   # Python deletes notes older than this
lite_mode: true                # quiet day -> holdings-only run (still sends a report, says so)
lite_max_turns: 12
lite_alert_proximity_pct: 3    # an open call this close to stop/target forces the full run
```

### US sections

```yaml
us:
  sections_allowed: [trade, invest, value, short]   # a US idea in any other section is dropped (gate us_section)
  min_closed_trade_calls_to_judge: 20   # the weekly recommends [invest, value] after this many
                                        #   closed US trade calls with a negative average
```

The default lists every section, so nothing is dropped. Narrowing it changes
which ideas get published: it is the owner's decision and a `ruleset_version`
bump. The weekly's "US closed calls by section" block gives the numbers.

### Self-update

```yaml
self_update:
  enabled: true
  branch: "main"               # only this branch is pulled; a device on another branch is left alone
  fetch_timeout_s: 60          # offline: run the current code, one log line, not an error
  lock_wait_s: 600             # another run holds data/.run.lock: wait, then skip the UPDATE (never the run)
```

Writer device only. See [operations: Self-update](operations.md#self-update).

### Sentinel Desk

The local GUI server ([gui.md](gui.md)).

```yaml
gui:
  host: "127.0.0.1"            # loopback only (127.0.0.1, ::1, localhost); anything else is refused
  port: 8765
  stale_hours: 26              # a source file older than this is marked stale
  archive_days: 90             # report snapshots kept in out/archive/
  job_timeout_min: 45          # a job started from the GUI is killed after this
  log_tail_lines: 2000         # most log lines one request returns
```

### Universe and data

```yaml
shortlist_india: 15
shortlist_us: 10
crypto_majors: ["bitcoin", "ethereum", "solana", ...]
benchmarks: ...                # scorecard comparison indices
news_feeds: ...                # Indian market + crypto RSS feeds, read by news.py
universe_india: "data/universe_india.csv"
universe_us: "data/universe_us.csv"
timezone: "Asia/Kolkata"
```

### World news and official data

How these fit together is in [how-it-works.md](how-it-works.md#world-news-flows-and-official-data).

```yaml
news_feeds_world:
  google_news:
    editions: {IN: "hl=en-IN&gl=IN&ceid=IN:en", US: "..."}   # edition parameters
    queries: [{q: "Federal Reserve", editions: [US, IN]}, ...] # built as q + when:1d
  publishers: [{url: ..., note: ...}]   # public RSS a publisher offers; drop one that stops answering
news:
  max_age_hours: 36          # entries older than this are dropped
  per_feed: 20               # entries read per feed
  workers: 4                 # feeds fetched at once (different hosts)
  per_host_gap_s: 1.0        # same host: one request at a time, this far apart
  cluster_similarity: 0.5    # word overlap at which two headlines are one story
  half_life_hours: 12        # recency weight halves every this many hours
  channel_weight: 0.5        # score bonus: the story touches a mapped channel
  holding_weight: 1.5        # ... names a holding or an open call
  candidate_weight: 0.75     # ... names a shortlist or value candidate
  events_ahead_days: 7       # global events in the daily brief (weekly: at least 10)
news_max_clusters: 25        # stories written to out/news.json
news_channels:               # transmission map: keywords -> channel -> sectors
  oil: {keywords: [...], india_sectors: [...], us_sectors: [...]}
  # channels shipped: fed_rates, dollar, oil, tariffs, china, geopolitics,
  # rupee, rbi, global_central_banks, ai_tech, india_policy
gdelt:
  enabled: true
  url: "https://api.gdeltproject.org/api/v2/doc/doc"
  queries: [{name: ..., query: ...}]  # one request per query per day (volume + tone)
world_levels:                # through the price store: level, 1-day, 5-day change
  - {symbol: "^TNX", name: "US 10Y yield", kind: "yield"}   # a yield also gets basis points
scrape:                      # the fetch policy (fetch.py)
  user_agent: "MarketSentinel/..."
  min_gap_s: 2               # per host; an entry's own gap_s can raise it
  timeout_s: 30
  allowed_domains: [{domain: ..., gap_s: ..., why: ...}]  # ONLY these are fetched
  not_allowed: [{domain: ..., why: ...}]                  # checked and refused, with the reason
official:
  flows_history_days: 20     # FII/DII days kept for the trend
  results_diff_pct: 2.0      # filed vs Yahoo (or reported) quarter: flag above this
  close_diff_pct: 0.5        # exchange close vs Yahoo close: flag above this
  pledge_rise_pp: 1.0        # promoter pledge up this many points QoQ: flag
  promoter_fall_pp: 1.0      # promoter holding down this many points QoQ: flag
  sources:                   # official URLs (they change; check the exchange's own site)
    fii_dii: ...
    bulk_deals: ...
    block_deals: ...
    bhavcopy: ...            # {ddmmyyyy} is filled in
    results: ...
    shareholding: ...        # {symbol} is filled in
```

```yaml
nse_mcp:                     # NSE's own MCP servers, called by Python only (docs/sources.md)
  enabled: true
  servers: {bhavcopy: "https://mcp.nseindia.in/bhavcopy/cm/mcp", cmmkt: "https://mcp.nseindia.in/cmmkt/mcp"}
  max_calls_per_run: 25      # network tool calls; cached repeats are free
  tools:                     # our need -> {server, tool}; a missing need switches that feature off
    breadth: {server: bhavcopy, tool: get_market_breadth}
    # also index_snapshot, index_valuation, market_mood, bulk_quote,
    # corporate_actions, stock_history, volume_analysis; there is no
    # fii_dii key because neither server offers flows
  history_file: "data/nse_history.jsonl"   # our own daily breadth/valuation log
chart:                       # scripts/chart.py; shadow checks only, no gate
  min_history: 200           # fewer sessions: "insufficient history"
  pivot_window: 5            # bars each side of a swing high/low
  level_merge_atr: 0.5       # pivots this close (in ATR) form one level
  extended_atr: 2.5          # extension above this is "extended"
  breakout_lookback: 55      # highest close of the prior N sessions
  breakout_volume_x: 1.5     # breakout volume vs its 50-day average
  images_max: 3              # entry/stop/target PNGs after a report
```

Adding a domain to `allowed_domains` (here or in `config.local.yaml`) is
the owner's decision, after reading that site's terms. As shipped, only the
GDELT API and NSE's MCP host (`mcp.nseindia.in`) are allowed; every NSE website source and NSDL's FPI pages are under
`not_allowed`, with the reason.

---

Sources and the terms behind each allow or refuse decision:
[sources.md](sources.md).

## Generated files in out/

All regenerable; none backed up.

| File                       | Written by       | Contents                                                                                                                     |
|----------------------------|------------------|------------------------------------------------------------------------------------------------------------------------------|
| `market_context.json`      | screener, news   | indices, world levels, FII/DII flows, commodities, crypto, per-market regimes; news.py adds headlines and data-quality flags |
| `news.json`                | news             | top stories (sources, channels, sectors, holdings, links), GDELT tone, global events ahead                                   |
| `official.json`            | official         | each official source's status, deals in watched names, close mismatches, filed results, shareholding                         |
| `fetch_cache/<date>/`      | fetch            | the day's fetched files and robots.txt; a `STOPPED_<host>` marker after a 403/429; two days kept                             |
| `shortlist.json`           | screener         | `india` and `us` candidate sections with technical metrics                                                                   |
| `lifecycle.json`           | lifecycle        | per-asset past/present facts, durability, flags                                                                              |
| `portfolio.json`           | portfolio        | your real positions, P&L, wallet snapshot                                                                                    |
| `risk.json`                | risk             | factor exposures, correlations, VaR, stress tests                                                                            |
| `intl.json`                | intl             | route costs, ETF premiums, LRS headroom                                                                                      |
| `open_calls.json`          | tracker          | calls still open or pending                                                                                                  |
| `closed_this_week.json`    | tracker          | post-mortem input                                                                                                            |
| `market_status.json`       | market_calendar  | open/closed flags, US session in IST                                                                                         |
| `usage.jsonl`              | usage            | one line per run: stages, Claude turns/tokens/cost, output measures; last ~400 kept                                          |
| `pre_gate.json`            | pregate          | per market: candidates removed before the analyst, with the reason; `shadow_trade_long` counts (21 vs 40 days, never used)   |
| `analyst_brief.json`       | brief            | the compact input the analyst reads first                                                                                    |
| `lite_run.json`            | brief            | written only on a quiet day; makes the message say "lite run"                                                                |
| `research_cache/<T>.json`  | Claude, research | per-ticker research note; deleted after 3 days                                                                               |
| `claude_last.json`         | run scripts      | the last `claude -p --output-format json` result, for usage.py                                                               |
| `price_cache.json`         | screener         | a year of close and volume per screened name; read by `/gp`, `/hp`, `/most`, `/des`; a cache miss adds one name              |
| `dividends_cache.json`     | terminal         | dividend history fetched by `/dvd`, kept 7 days                                                                              |
| `ask_log.json`             | terminal         | `/ask` calls today, for the daily cap                                                                                        |
| `telegram_consumer.lock`   | portfolio        | the lock `poll` and `listen` share so only one reads Telegram updates                                                        |
| `listen_offset.json`       | portfolio        | update offset for a reader device's listener (a writer keeps it in the ledger db)                                            |
| `terminal_gp_*.png`        | terminal         | the last `/gp` chart per ticker, at most 200 KB                                                                              |
| `earnings.json`            | earnings         | reporters in the window with the measured reaction; upcoming reporters; blind flags                                          |
| `ipo_raw.json`, `ipo.json` | ipo              | the feed and the computed analysis                                                                                           |
| `ipo_docs/<slug>/`         | ipo_doc          | the RHP, `pages.json` and `pages/<N>.txt`, `sections.json`, `status.json`; deleted 7 days after listing                      |
| `ipo_docs/fetch_log.jsonl` | ipo_doc          | every SEBI request with status and seconds, last 500                                                                         |
| `ipo_analysis_prev.json`   | run_daily        | yesterday's analysis: names still-open issues for the docs stage                                                             |
| `ipo_docs/index.json`      | ipo_doc          | which live issues have a document, for the analyst                                                                           |
| `report.json`              | Claude           | the India research output                                                                                                    |
| `report_us.json`           | Claude           | the US research output                                                                                                       |
| `week_ahead.json`          | Claude           | Sunday calendar and levels                                                                                                   |
| `scorecard.json`           | scorecard        | weekly performance, epochs, invariants                                                                                       |
| `attribution.json`         | attribution      | follow-through, MAE, P&L split                                                                                               |
| `health_warnings.txt`      | run scripts      | advisory self-test failures to surface                                                                                       |
| `self_update.json`         | self_update      | today's update decision: action, the `🔄 Updated to` line, SYSTEM HEALTH lines, rollback alert                               |
| `self_update.log`          | run scripts      | the update's log lines, copied into the run log                                                                              |
| `run_*.log`                | run scripts      | full run logs, last 30 kept                                                                                                  |
| `archive/<date>/`          | archive_reports  | that day's report files, kept `gui.archive_days`                                                                             |
| `gui_jobs/`                | gui_server       | one log and one status file per job started from the GUI, last 50                                                            |
| `gui_token`                | gui_server       | the running server's session token (mode 0600); replaced at every start                                                      |
| `gui.pid`                  | gui_server       | PID of the server                                                                                                            |

---

## Glossary

| Term                    | Meaning                                                                                                         |
|-------------------------|-----------------------------------------------------------------------------------------------------------------|
| **ATR**                 | Average True Range — how much a stock typically moves in a day, as a %. Every stop and target is scaled by it.  |
| **Geometry gate**       | Rejects targets that are not reachable at the asset's own volatility, and stops that sit inside daily noise.    |
| **Classification gate** | Enforces that the section label matches the stated horizon, so a 2-week trade cannot be labelled an investment. |
| **Net edge**            | Expected return after all costs *and* tax. The only figure that decides whether an idea publishes.              |
| **MAE**                 | Maximum Adverse Excursion — how far a call went underwater before recovering. Diagnoses entry timing.           |
| **Ruleset epoch**       | A version marker so a rule change can be measured honestly without erasing history.                             |
| **Funnel**              | screened → considered → proposed → published, with a named reason for every drop.                               |
| **Portfolio governor**  | Advisory cap on simultaneous open calls; past the cap, every new idea must name a position to exit.             |
| **Durability score**    | 0–100 from eight named fundamental components. A checklist, not a forecast.                                     |
| **Follow-through**      | Share of your real money actually in names the system recommended.                                              |
| **FIFO lot**            | First-in-first-out tax lot. Positions are always derived from the ledger this way, never stored.                |
| **Marginal tax**        | Tax this sale *adds* to your year, given what you have already realised. Correct where a flat rate is not.      |
| **Sec 112A**            | Indian listed equity LTCG, 12.5% + cess, with a ₹1.25 lakh annual exemption.                                    |
| **Sec 112**             | LTCG on foreign shares and non-equity funds, 12.5%, **no** exemption.                                           |
| **Sec 115BBH**          | Crypto/VDA taxation. 30% + cess flat, and losses offset nothing.                                                |
| **LRS**                 | Liberalised Remittance Scheme — $250k/year for overseas investment.                                             |
| **TCS**                 | Tax Collected at Source, 2% above ₹10 lakh of LRS remittance. Creditable against your tax.                      |
| **Schedule FA**         | Annual ITR disclosure of foreign assets. Calendar year, peak value, ITR-2/3 only.                               |
| **GMP**                 | Grey Market Premium on an IPO. Unofficial, unregulated, frequently manipulated.                                 |
| **ASBA**                | The IPO application mechanism that blocks funds in your bank account.                                           |
| **OFS**                 | Offer For Sale — IPO proceeds going to existing shareholders, not into the business.                            |

---

[← Back to README](../README.md) · [Hardening roadmap →](../HARDENING.md)
