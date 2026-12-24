[← Back to README](../README.md)

# Every command in one place

One page that lists every command and says which guide explains it. It is a
map, not the source of truth: flags, example output and edge cases live in the
guide named in the last column. When a command is added, changed or removed,
this page is updated in the same change (see the
[documentation contract](../CLAUDE.md)).

- [Telegram: trades, cash and ledgers](#telegram-trades-cash-and-ledgers)
- [Telegram: IPO applications](#telegram-ipo-applications)
- [Telegram: Sentinel Terminal](#telegram-sentinel-terminal)
- [Run the pipeline](#run-the-pipeline)
- [Check health](#check-health)
- [Portfolio, tax and planning](#portfolio-tax-and-planning)
- [Research and analytics](#research-and-analytics)
- [Calls, compliance and scorecard](#calls-compliance-and-scorecard)
- [Delivery, state and setup](#delivery-state-and-setup)
- [Which guide to open](#which-guide-to-open)

Full syntax with comments for every shell command:
[reference.md](reference.md#command-index).

---

## Telegram: trades, cash and ledgers

Only messages from your own chat id are accepted. Commands are read by
`portfolio.py poll` (cron, every 15 minutes) or answered within seconds when
`portfolio.py listen` is running.

| Command                                  | Does                                                     | Guide                                                               |
|------------------------------------------|----------------------------------------------------------|---------------------------------------------------------------------|
| `/buy TICKER QTY PRICE [purpose] [date]` | Register a purchase                                      | [portfolio-and-tax.md](portfolio-and-tax.md#every-telegram-command) |
| `/sell TICKER QTY PRICE [date]`          | Register a sale, FIFO matched                            | same                                                                |
| `/holdings`                              | Positions, P&L, days to long-term                        | same                                                                |
| `/wallet`                                | Cash balance and this FY's tax position                  | same                                                                |
| `/deposit AMOUNT [usd]`                  | Add cash                                                 | same                                                                |
| `/withdraw AMOUNT [usd]`                 | Record a withdrawal                                      | same                                                                |
| `/fx [RATE\|off]`                        | Show, set or clear the USD/INR rate                      | same                                                                |
| `/list [n\|trades\|cash\|ipo\|voided]`   | Recent entries across all ledgers, with IDs              | same                                                                |
| `/delete ID [confirm]`                   | Preview, then void an entry (soft delete)                | same                                                                |
| `/restore ID`                            | Un-void an entry                                         | same                                                                |
| `/undo`                                  | Void the last trade and its cash row                     | same                                                                |
| `/alias TICKER YAHOOSYM`                 | Fix a broken price feed                                  | same                                                                |
| `/price TICKER VALUE`                    | Manual price when no feed exists                         | same                                                                |
| `/diagnose`                              | Why the portfolio is at a loss: market part vs pick part | [reports.md](reports.md)                                            |
| `/card TICKER`                           | Full idea card from today's report                       | [reports.md](reports.md)                                            |
| `/help [command\|cli]`                   | Command list, detail for one, or the terminal commands   | [reference.md](reference.md#command-index)                          |

## Telegram: IPO applications

| Command                        | Does                                              | Guide                                                               |
|--------------------------------|---------------------------------------------------|---------------------------------------------------------------------|
| `/ipo`                         | Open applications and the budget they hold        | [portfolio-and-tax.md](portfolio-and-tax.md#every-telegram-command) |
| `/ipo applied NAME AMOUNT`     | Record an application (blocks the IPO budget)     | same                                                                |
| `/ipo released NAME`           | Funds unblocked: not allotted, or refunded        | same                                                                |
| `/ipo allotted NAME QTY PRICE` | Close it and register the buy                     | same                                                                |
| `/ipo doc NAME URL`            | Supply the offer document when it cannot be found | same                                                                |
| `/ipo why NAME`                | Why the offer document was or was not read        | same                                                                |

## Telegram: Sentinel Terminal

Read-only. They answer from local caches with no Claude call, except `/ask`.
The same codes work from a shell: `python3 scripts/terminal.py CODE ...`.

| Command                   | Does                                                     | Guide                                                           |
|---------------------------|----------------------------------------------------------|-----------------------------------------------------------------|
| `/des TICKER`             | Price, 52-week range, P/E, results date, your holding    | [terminal.md](terminal.md#the-commands)                         |
| `/fa TICKER`              | Multi-year financials and durability score               | same                                                            |
| `/rv TICKER`              | Same-industry peers ranked                               | same                                                            |
| `/gp TICKER [3m\|6m\|1y]` | Price chart with averages and levels                     | same                                                            |
| `/hp TICKER`              | Last 10 sessions                                         | same                                                            |
| `/eqs [preset]`           | Screens over the universe                                | same                                                            |
| `/wei`                    | World indices, FX, commodities, regimes                  | same                                                            |
| `/most`                   | Top gainers, losers, volume spikes                       | same                                                            |
| `/eco`                    | This week's economic and results calendar                | same                                                            |
| `/ern TICKER`             | Last results, reaction, computed stance                  | same                                                            |
| `/n TICKER`               | Cached headlines                                         | same                                                            |
| `/port`                   | Risk contribution, VaR, stress tests                     | same                                                            |
| `/dvd TICKER`             | Dividend history and yield                               | same                                                            |
| `/ask TICKER question`    | One short Claude answer (off by default, uses Pro usage) | [terminal.md](terminal.md#ask-the-one-command-that-uses-claude) |

After adding or renaming a Telegram command, run
`python3 scripts/portfolio.py set-menu` so it shows when you type `/`.

---

## Run the pipeline

| Command                                 | Does                                                         | Guide                                      |
|-----------------------------------------|--------------------------------------------------------------|--------------------------------------------|
| `bash scripts/run_daily.sh [--force]`   | India pre-open run (07:15 IST)                               | [run-india.md](run-india.md)               |
| `bash scripts/run_us.sh [--force]`      | US pre-open run (the gate picks the slot)                    | [run-us.md](run-us.md)                     |
| `bash scripts/run_weekly.sh`            | Scorecard and week ahead, safe any day                       | [reports.md](reports.md)                   |
| `bash scripts/self_update.sh --dry-run` | Show what the next run would pull; no merge, tests or writes | [operations.md](operations.md#self-update) |
| `bash scripts/ab_check.sh [OLD_REF]`    | Old vs new pipeline on the same day                          | [operations.md](operations.md)             |
| `python3 scripts/usage.py show`         | Last runs: wall time, Claude turns, tokens                   | [operations.md](operations.md)             |
| `python3 scripts/archive_reports.py`    | Snapshot today's reports (the run scripts do this)           | [gui.md](gui.md#past-reports)              |

`--force` ignores the market calendar. Every run script pulls verified code
first and rolls back if the self-test suite fails.

## Sentinel Desk (local GUI)

| Command                                   | Does                                  | Guide            |
|-------------------------------------------|---------------------------------------|------------------|
| `bash scripts/gui.sh`                     | Start the server                      | [gui.md](gui.md) |
| `python3 scripts/gui_server.py serve`     | The same, with `--port N` or `--open` | [gui.md](gui.md) |
| `python3 scripts/gui_server.py token`     | Print the running server's token      | [gui.md](gui.md) |
| `python3 scripts/gui_server.py routes`    | List the API routes                   | [gui.md](gui.md) |

Jobs you can start from the Runs screen, and what each costs:
[gui.md](gui.md#jobs-and-what-each-costs).

## Check health

| Command                                                      | Does                                          | Guide                                      |
|--------------------------------------------------------------|-----------------------------------------------|--------------------------------------------|
| `python3 tests/run_tests.py [-v] [--critical-only] [FILTER]` | The self-test suite                           | [operations.md](operations.md)             |
| `python3 scripts/docs_check.py`                              | Docs drift: links, config keys, commands      | [reference.md](reference.md#command-index) |
| `bash scripts/doctor.sh`                                     | Every requirement, with the exact fix         | [operations.md](operations.md)             |
| `python3 scripts/config_loader.py get KEY`                   | One config value, `config.local.yaml` applied | [reference.md](reference.md#configyaml)    |
| `python3 scripts/market_calendar.py status`                  | Are NSE and NYSE open today?                  | [operations.md](operations.md)             |
| `bash scripts/install_hooks.sh`                              | Optional pre-commit docs hook                 | [reference.md](reference.md#command-index) |

## Portfolio, tax and planning

| Command                                                                                | Does                                         | Guide                                                                             |
|----------------------------------------------------------------------------------------|----------------------------------------------|-----------------------------------------------------------------------------------|
| `python3 scripts/portfolio.py show\|check\|export\|list\|poll\|listen\|help\|set-menu` | Ledger tools behind the Telegram commands    | [portfolio-and-tax.md](portfolio-and-tax.md)                                      |
| `python3 scripts/portfolio.py delete ID [--yes]` / `restore ID`                        | Void or un-void (writer device only)         | same                                                                              |
| `python3 scripts/plan.py buy\|sell TICKER ...`                                         | Fees, tax and position size before you trade | [portfolio-and-tax.md](portfolio-and-tax.md#planning-a-trade-before-you-place-it) |
| `python3 scripts/plan.py taxbook [FY]`                                                 | Realised gains and tax for a financial year  | same                                                                              |
| `python3 scripts/plan.py capital`                                                      | The one planning-capital number              | same                                                                              |
| `python3 scripts/costs.py table`                                                       | Round-trip cost by ticket size               | [portfolio-and-tax.md](portfolio-and-tax.md#the-fee-and-tax-engine)               |
| `python3 scripts/intl.py routes AMOUNT` / `premium`                                    | Cheapest global route, ETF premium vs NAV    | [international.md](international.md)                                              |

## Research and analytics

| Command                                                     | Does                                           | Guide                                      |
|-------------------------------------------------------------|------------------------------------------------|--------------------------------------------|
| `python3 scripts/screener.py [--force] [--markets M]`       | The quant screen                               | [how-it-works.md](how-it-works.md)         |
| `python3 scripts/pregate.py [india\|us\|both]`              | Drop candidates no setup could pass            | same                                       |
| `python3 scripts/brief.py build MARKET`                     | Write `out/analyst_brief.json`                 | same                                       |
| `python3 scripts/lifecycle.py build\|show\|one T\|universe` | Durability dossiers                            | same                                       |
| `python3 scripts/value.py [show]`                           | Value screen                                   | same                                       |
| `python3 scripts/earnings.py scan\|show\|enrich`            | Recent results and price reaction              | [reports.md](reports.md)                   |
| `python3 scripts/news.py [india\|us\|weekly]`               | World and market news                          | [sources.md](sources.md)                   |
| `python3 scripts/official.py run\|status`                   | Official exchange data the fetch policy allows | [sources.md](sources.md)                   |
| `python3 scripts/nse_mcp.py tools\|call\|status`            | NSE's own MCP servers                          | [sources.md](sources.md)                   |
| `python3 scripts/chart.py [TICKER]`                         | Chart features                                 | [sources.md](sources.md)                   |
| `python3 scripts/fetch.py check URL`                        | Would the fetch policy fetch this URL?         | [sources.md](sources.md)                   |
| `python3 scripts/risk.py analyse`                           | Factors, VaR, stress tests                     | [how-it-works.md](how-it-works.md)         |
| `python3 scripts/attribution.py report\|diagnose`           | Follow-through, MAE, P&L split                 | [reports.md](reports.md)                   |
| `python3 scripts/ipo.py docs\|enrich\|check\|calendar`      | IPO documents, budget, live issues             | [reports.md](reports.md)                   |
| `python3 scripts/ipo_doc.py diagnose "NAME" [--fetch]`      | Each step of one offer-document lookup         | [reports.md](reports.md)                   |
| `python3 scripts/lessons.py check`                          | Are lessons dated, scoped and fresh?           | [how-it-works.md](how-it-works.md)         |
| `python3 scripts/research.py list\|prune`                   | Per-ticker research notes                      | [how-it-works.md](how-it-works.md)         |
| `python3 scripts/prices.py status\|show T`                  | Price database                                 | [reference.md](reference.md#command-index) |

## Calls, compliance and scorecard

| Command                                                                   | Does                         | Guide                                |
|---------------------------------------------------------------------------|------------------------------|--------------------------------------|
| `python3 scripts/tracker.py log\|evaluate\|export\|export_closed\|repair` | The call ledger              | [reports.md](reports.md)             |
| `python3 scripts/scorecard.py`                                            | Weekly performance           | [reports.md](reports.md)             |
| `python3 scripts/compliance.py status\|snapshot\|report YEAR\|remit`      | Schedule FA and LRS headroom | [international.md](international.md) |

## Delivery, state and setup

| Command                                                            | Does                               | Guide                          |
|--------------------------------------------------------------------|------------------------------------|--------------------------------|
| `python3 scripts/send_telegram.py test\|daily\|us\|weekly\|resend` | Deliver or re-deliver a report     | [operations.md](operations.md) |
| `bash scripts/sync.sh push\|pull`                                  | Encrypted state backup and restore | [operations.md](operations.md) |
| `python3 scripts/state.py dump\|status\|restore\|telegram`         | The encrypted dumps                | [operations.md](operations.md) |
| `python3 scripts/fetch_universe.py`                                | Rebuild screening universes        | [setup.md](setup.md)           |
| `bash cron/setup_cron.sh`                                          | Install the schedule               | [setup.md](setup.md)           |

---

## Which guide to open

| You want to...                                     | Open                                         |
|----------------------------------------------------|----------------------------------------------|
| Install and schedule everything                    | [setup.md](setup.md)                         |
| Understand the gates and the design                | [how-it-works.md](how-it-works.md)           |
| Test or operate the India run                      | [run-india.md](run-india.md)                 |
| Test or operate the US run                         | [run-us.md](run-us.md)                       |
| Read a report block                                | [reports.md](reports.md)                     |
| Register trades, use the wallet, see the tax maths | [portfolio-and-tax.md](portfolio-and-tax.md) |
| Look up a ticker from your phone                   | [terminal.md](terminal.md)                   |
| Invest abroad, premiums, Schedule FA               | [international.md](international.md)         |
| Fix something that broke                           | [operations.md](operations.md)               |
| Run the local GUI                                  | [gui.md](gui.md)                             |
| Check a data source's terms                        | [sources.md](sources.md)                     |
| Find a config key, file or glossary term           | [reference.md](reference.md)                 |
