[← Back to README](../README.md)

# Sentinel Desk: the local GUI

A local, single-user window onto what Market Sentinel already produces: a
server, its API and the screens. The design rules are in
[gui-design.md](gui-design.md).

- [Start and stop](#start-and-stop)
- [Screens](#screens)
- [Settings](#settings)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Rebuilding the screens](#rebuilding-the-screens)
- [The token and what protects it](#the-token-and-what-protects-it)
- [Reader and writer](#reader-and-writer)
- [Using it from another machine](#using-it-from-another-machine)
- [Jobs and what each costs](#jobs-and-what-each-costs)
- [Past reports](#past-reports)
- [The API](#the-api)

## Start and stop

```bash
bash scripts/gui.sh                      # Mac: opens the browser; phone: prints the URL
python3 scripts/gui_server.py serve --port 9000
python3 scripts/gui_server.py token      # the running server's token
python3 scripts/gui_server.py routes     # every API route
```

Stop it with Ctrl+C, or `kill "$(cat out/gui.pid)"`. It needs no new package.
Settings are under `gui:` in [config.yaml](reference.md#sentinel-desk).

Pipeline scripts and `gui_api.py` are reloaded when they change, so a
self-update is picked up on the next request. A change to `gui_server.py`
itself needs a restart.

## Screens

| Screen | What it shows |
|---|---|
| Today | Regime per market, run health and warnings, portfolio value, today's reports, events and live IPOs, open calls |
| Reports | The India, US and weekly reports as sections, for the latest or an archived date |
| Ideas | Today's ideas and near misses across both markets; selecting one opens its chart, features, research and news |
| Calls | Published calls, filtered by market, status and ruleset version, with a summary per market |
| Portfolio | Totals, holdings with their FIFO lots, allocation, and market versus stock picking |
| Ledger | Every trade, cash and IPO row with the ids `/list` shows; Buy, Sell, Deposit, Withdraw, FX, Alias, Price, Undo, Void and Restore |
| Value book | Value names with fair value, method and date, price, margin of safety, tranches bought and planned, the next tranche, flags and verdict, and gold or silver rebalance lines |
| IPOs | Live issues with band, lot cost, budget fit, verdict and offer document; each issue's facts marked verified or unverified with page and quote; applications, releases, allotments and supplying a document; past verdicts |
| Tax | Realised short term, long term and crypto figures, estimated tax, each sale with the FIFO lots it consumed, lots within 60 days of long term, and the rates used |
| International | Route costs for an amount you enter, India-listed ETF premiums to NAV, LRS headroom and Schedule FA |
| Calls | Published calls, filtered by market, status and ruleset version, with a summary per market |
| Scorecard | Each ruleset and market on its own: hit rate, return, expectancy and the spread of R results; the counter checks; the weekly report; attribution |
| Shadow checks | What each shadow check would have blocked or passed. A group under 20 closed calls shows "not enough data" and no rates |
| Markets | World (regimes, indices, commodities, crypto), Movers, Calendar, News, and Official (each source's status, NSE context, close mismatches, corporate actions) |
| Terminal | Terminal codes with history (Up and Down), Tab completion and quick picks for the selected ticker; `/gp` shows its image and a link to the live chart; `/ask` shows the calls left today before you send |
| Pipeline | The funnel for a date, what the pre-gate removed and why, 60 days of funnel history, active lessons and the analyst brief |
| Runs & logs | Start jobs, watch their logs live, and read past runs with their wall time, Claude turns, tokens and stage times |
| Health | Device role, version, self-update, backup, listener, cron and data freshness, each with the command that fixes it |
| Settings | Appearance, your values, every config key, and version details |

Each form shows the Telegram command it will run. Buy and Sell show Python's
preview of fees and tax before **Register** turns on. Voiding shows what will be
voided and needs a second click. On a reader every write control is off.

Under 768px wide the sidebar becomes a tab bar and the inspector a sheet. The
theme follows the system unless you pick Light or Dark at the foot of the
sidebar.

## Settings

- **Appearance** (theme, reduced motion, compact density) is kept in this
  browser only.
- **Your values** are the keys listed in `config.local.example.yaml`. Save
  first shows the change to `config.local.yaml` line by line; nothing is
  written until you choose **Write the file**.
- **All config** is read only and searchable, with secrets redacted. A key
  that is documented opens its section of [reference.md](reference.md).
- **About** shows the version, build hash, server process id and where the
  token file is. The token itself is never shown.

## Keyboard shortcuts

| Keys | Action |
|---|---|
| Cmd K (Ctrl K elsewhere) | Command palette: screens, tickers, Terminal codes such as `des TCS`, ledger verbs such as `buy RELIANCE 12 1418` |
| Cmd I (Ctrl I) | Show or hide the inspector |
| Esc | Close the sheet, menu or inspector |
| `g` then `t`, `r`, `p`, `l`, `c` | Today, Reports, Portfolio, Ledger, Calls |
| `/` | Search the table |
| Up, Down, Enter | Move the row selection, open the row |
| `?` | The list of shortcuts |

## Rebuilding the screens

The built page in `gui/dist/` is committed, so running Sentinel Desk needs no
Node. Changing anything under `gui/` does:

```bash
cd gui
npm ci              # first time only
npm run check       # typecheck, tests, build, and write dist/BUILD_HASH
```

The server picks up a new `dist/` on the next page load. For live reload, start
the Python server and then, in `gui/`:

```bash
SENTINEL_TOKEN="$(python3 ../scripts/gui_server.py token)" npm run dev
```

The frontend only formats. Money, percentages and levels come from Python.

## The token and what protects it

A web page in any browser tab can send requests to `127.0.0.1`, so localhost
alone is not protection.

- The server binds only `127.0.0.1`, `::1` or `localhost`, and refuses to
  start on anything else.
- A request whose `Host` header is not one of those on the server's port gets
  421.
- Each start writes a new random token to `out/gui_token` (mode 0600) and puts
  it in the page. Every `/api/` request needs it in `X-Sentinel-Token`.
- Every `OPTIONS` request gets 403 with no CORS headers, so another site can
  never call the API.
- Writes are `POST` with `Content-Type: application/json`, at most 64 KB.
- No shell: each job is a fixed command.

The page at `/` contains the token and needs none to load. **Any program or
user that can open a connection to this machine's loopback port can read it.**
That is fine on your own phone or Mac; do not run it on a machine you share.

## Reader and writer

The device role (`data/device_role`) applies exactly as it does elsewhere. On
a **reader** every ledger write is refused with the reason, and only the
checks-only jobs run. These still work on a reader: all the reads, the buy and
sell previews, Terminal codes and `/help`, live prices, and editing this
device's own `config.local.yaml`.

Trades go through the same code as Telegram (`portfolio.handle_rich`), so fees,
the wallet and FIFO behave identically. Each write adds a line to
`data/gui_audit.jsonl` (last 2000 kept).

Saving a setting rewrites `config.local.yaml`: **comments in it are lost**. The
previous file is kept as `config.local.yaml.bak`. Only keys listed in
`config.local.example.yaml` can be changed.

## Using it from another machine

Do not open the port. Tunnel over SSH and browse to the same local address:

```bash
ssh -L 8765:127.0.0.1:8765 phone
# then, on this machine: http://127.0.0.1:8765/
```

Use the same port on both ends, or the Host check refuses the request.

## Jobs and what each costs

| Job | Runs | Cost | Confirm phrase | On a reader |
|---|---|---|---|---|
| `run_india`, `run_us`, `run_weekly` | the full run | Claude Pro usage, and sends Telegram | `spend-pro-usage` | no |
| `resend` | `send_telegram.py resend` | a Telegram message | `send-telegram` | no |
| `ipo_docs` | `ipo.py docs` | downloads PDFs | none | no |
| `ipo_why_fetch` (takes a name) | `ipo_doc.py diagnose NAME --fetch` | downloads | none | no |
| `self_update_dry` | `self_update.sh --dry-run` | a git fetch | none | no |
| `tests`, `tests_critical`, `doctor`, `docs_check` | checks | time; `doctor` also sends a Telegram test message | none | yes |
| `market_calendar`, `state_status`, `official_status`, `nse_mcp_status`, `prices_status`, `usage_show`, `lessons_check` | status reports | none | none | yes |

One job of each name runs at a time, and a pipeline run is refused while
another run holds `data/.run.lock`. A job is killed after
`gui.job_timeout_min`. Output goes to `out/gui_jobs/` (last 50 kept). Jobs keep
running if the browser closes. If the **server** is stopped, a running job
continues, but nothing enforces its time limit and its exit code is not
recorded (it shows as `unknown`).

A job that spends Claude usage or sends Telegram opens a confirmation that
states the cost first. The time it quotes is the median of the last 10
successful runs of that kind. The button is off while a run holds the lock,
while the same job is running, and on a reader for writer-only jobs. Logs
stream as the job writes them, and a dropped stream resumes where it stopped.

## Past reports

Each run copies that day's report files to `out/archive/<date>/`, kept for
`gui.archive_days`. **There is no backfill**: history starts with the first run
after this release.

## The API

Every `GET` answers
`{"ok": true, "as_of": ..., "sources": [{path, mtime, age_h, stale}], "data": ...}`.
When a file has not been written, `data` is `null` and `reason` names the
command that writes it; a partly built answer lists these under `missing`.

- Reads use the local price cache and never fetch, except when asked:
  `/api/prices/<ticker>?fetch=1` and `/api/portfolio?live=1`. Two things reach
  the network by nature: Terminal codes (as on Telegram) and `/api/ipo/why`,
  which reads SEBI's lists.
- Money is totalled **per currency**. Dollar and rupee figures are never added.
- `/api/prices` can only return what the price store keeps (about 400 days), so
  `range=2y` is shorter than two years and the 200-day average starts late.
- `/api/jobs/<id>/stream` is server-sent events. A browser `EventSource` cannot
  send the token header, so read the stream with `fetch`.
