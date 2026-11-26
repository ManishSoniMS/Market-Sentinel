[← Back to README](../README.md)

# Command and config reference

- [Command index](#command-index)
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
```

### Check health

```bash
python3 tests/run_tests.py             # the self-test suite, ~2s
python3 tests/run_tests.py plan        # only matching tests
python3 tests/run_tests.py -v          # show passes too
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

python3 scripts/risk.py analyse              # factor, VaR, stress tests
python3 scripts/attribution.py report        # follow-through, MAE, P&L split
python3 scripts/scorecard.py                 # weekly performance
python3 scripts/intl.py routes 50000         # cheapest global route
python3 scripts/intl.py premium              # ETF premium vs NAV
python3 scripts/ipo.py docs                  # download each live issue's RHP, find its sections
python3 scripts/ipo.py enrich             # check analyst facts against the RHP, then the IPO block
python3 scripts/ipo.py check                 # IPO budget, wallet, open applications
python3 scripts/ipo.py calendar              # live mainboard issues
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
/alias TICKER YAHOOSYM                   fix a broken price feed
/price TICKER VALUE                      manual price when no feed exists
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
├── config.yaml                every rate, cap, threshold and gate
├── requirements.txt
├── .env                       secrets — gitignored, never synced
│
├── docs/
│   ├── how-it-works.md        plain English, then technical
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
│   ├── sync.sh                state push/pull
│   ├── docs_check.py          docs drift detector (links, config keys, commands)
│   ├── install_hooks.sh       optional git pre-commit hook (docs + critical tests)
│   ├── hooks/docs_gate.sh     Claude Code Stop hook behind docs_check.py
│   │
│   ├── analyst_prompt_daily.md    the India research contract
│   ├── analyst_prompt_us.md       the US research contract
│   ├── analyst_prompt_weekly.md   the Sunday contract
│   │
│   ├── screener.py            quant screen + market context + regimes
│   ├── lifecycle.py           past/present/future dossiers
│   ├── earnings.py            fresh results, measured reaction, stances (out/earnings.json)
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
│   ├── ipo_doc.py             offer-document fetch, section finder, quote check, units, verdict gate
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
│   ├── ipo_log.jsonl          IPO verdicts, fact sheets and checks for later review
│   ├── ipo_doc_urls.json      offer-document links you sent with /ipo doc (gitignored with data/)
│   ├── nse_holidays.csv       maintain each January
│   ├── us_holidays.csv        optional — NYSE is computed from rules
│   ├── us_early_close.csv     optional — also computed
│   ├── universe_india.csv     regenerable
│   ├── universe_us.csv        regenerable
│   ├── device_role            writer | reader (gitignored)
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
  invest: 365
  short: 1
  crypto: 30
```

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
ruleset_version: "v2.6"      # bump ONLY when rules change what gets published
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
  assumed_ticket_inr: 3000       # ← SET TO YOUR TYPICAL ORDER SIZE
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
    # ...
  tax:
    stcg_equity_pct: 20.8        # Sec 111A
    ltcg_equity_pct: 13.0        # Sec 112A (₹1.25L/yr exempt)
    crypto_pct: 31.2             # flat, no set-off
    nonequity_etf_short_pct: 31.2  # ← SET TO YOUR SLAB
    nonequity_etf_long_pct: 12.5
    intraday_slab_pct: 31.2        # ← SET TO YOUR SLAB
```

> Two of those depend on **your** income: the slab rates. Set them correctly
> or every short-term figure is wrong for you.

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
  assumed_capital_inr: 25000    # fallback if portfolio.json is missing
  min_days_before_close: 1
  analyse_sme: false            # SME lots are ~₹1.2L, out of range
  pre_ipo_markup_flag_pct: 25   # shares issued in the last 12 months this far below
                                # the upper band are flagged on the card
  use_gmp_as_sentiment_only: true
```

### Universe and data

```yaml
shortlist_india: 15
shortlist_us: 10
crypto_majors: ["bitcoin", "ethereum", "solana", ...]
benchmarks: ...                # scorecard comparison indices
news_feeds: ...                # RSS sources for the sentiment layer
universe_india: "data/universe_india.csv"
universe_us: "data/universe_us.csv"
timezone: "Asia/Kolkata"
```

---

## Generated files in out/

All regenerable; none backed up.

| File                       | Written by      | Contents                                                                        |
|----------------------------|-----------------|---------------------------------------------------------------------------------|
| `market_context.json`      | screener        | indices, commodities, crypto, headlines, per-market regimes, data-quality flags |
| `shortlist.json`           | screener        | `india` and `us` candidate sections with technical metrics                      |
| `lifecycle.json`           | lifecycle       | per-asset past/present facts, durability, flags                                 |
| `portfolio.json`           | portfolio       | your real positions, P&L, wallet snapshot                                       |
| `risk.json`                | risk            | factor exposures, correlations, VaR, stress tests                               |
| `intl.json`                | intl            | route costs, ETF premiums, LRS headroom                                         |
| `open_calls.json`          | tracker         | calls still open or pending                                                     |
| `closed_this_week.json`    | tracker         | post-mortem input                                                               |
| `market_status.json`       | market_calendar | open/closed flags, US session in IST                                            |
| `earnings.json`            | earnings        | reporters in the window with the measured reaction; upcoming reporters; blind flags |
| `ipo_raw.json`, `ipo.json` | ipo             | the feed and the computed analysis                                              |
| `ipo_docs/<slug>/`         | ipo_doc         | the RHP, `pages.json` and `pages/<N>.txt`, `sections.json`, `status.json`; deleted 7 days after listing |
| `ipo_docs/index.json`      | ipo_doc         | which live issues have a document, for the analyst                              |
| `report.json`              | Claude          | the India research output                                                       |
| `report_us.json`           | Claude          | the US research output                                                          |
| `week_ahead.json`          | Claude          | Sunday calendar and levels                                                      |
| `scorecard.json`           | scorecard       | weekly performance, epochs, invariants                                          |
| `attribution.json`         | attribution     | follow-through, MAE, P&L split                                                  |
| `health_warnings.txt`      | run scripts     | advisory self-test failures to surface                                          |
| `run_*.log`                | run scripts     | full run logs, last 30 kept                                                     |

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
