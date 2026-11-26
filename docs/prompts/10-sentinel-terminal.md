# Task 10 — Sentinel Terminal: Bloomberg-style functions from free data

Prerequisite: `CLAUDE.md` Part B rules. Uses the command registry from
task 04 and the capital function from task 08; if either is missing, build
the minimum needed and say so.

---

## Scope decision — read this first

The owner asked to reverse-engineer the Bloomberg Terminal, possibly with
the REA tool (`github.com/morluto/rea`). **Do not do that, and do not
install REA.** Three reasons:

1. Bloomberg's software is licensed, and its licence does not permit
   reverse engineering. REA's own README limits it to software you own or
   are authorised to examine.
2. It would not help. A terminal's value is its licensed data feeds, which
   come from Bloomberg's servers. Decompiling the client yields screens, not
   data.
3. REA is a Node.js MCP server plus native decompilers. Adding that to a
   pipeline that runs on an old phone works against task 11's resource goal.

What the owner actually wants is what makes a terminal useful: type a short
code, get a dense, reliable answer in seconds. That can be built legally from
data this project already collects. Build that.

## What to build

On-demand commands, answered by **Python only** from local caches, with no
Claude call (zero Pro usage), each fitting one Telegram message. Names
follow familiar terminal mnemonics so they are easy to remember:

| Command         | Answers                                                                                                                       | Data source already in the project |
|-----------------|-------------------------------------------------------------------------------------------------------------------------------|------------------------------------|
| `/des TICKER`   | Description: name, sector, market cap, price, 52-week range, P/E, P/B, dividend yield, next results date, your holding if any | `lifecycle.json`, price cache      |
| `/fa TICKER`    | 4–5 year table: revenue, EBITDA, PAT, margins, ROE, D/E, operating cash flow; durability score with components                | lifecycle dossier                  |
| `/rv TICKER`    | Relative value: same-industry peers in the universe, ranked by P/E, P/B, ROE, growth; where the ticker sits                   | lifecycle dossiers                 |
| `/gp TICKER [3m | 6m                                                                                                                            | 1y]`                               | Price chart as an image with 20/50/200-day averages, support/resistance | price cache |
| `/hp TICKER`    | Last 10 sessions: close, change, volume vs average                                                                            | price cache                        |
| `/eqs [value    | quality                                                                                                                       | momentum                           |dividend|near52wlow|results]` | Screens over the universe | `value.py` (task 09), screener data, `earnings.json` (task 07) |
| `/wei`          | World indices, USD/INR, crude, gold, silver, BTC; regime state per market                                                     | `market_context.json`              |
| `/most`         | Today's top gainers, losers and volume spikes in the universe                                                                 | screener data                      |
| `/eco`          | This week's economic and results calendar                                                                                     | `week_ahead.json`, `earnings.json` |
| `/ern TICKER`   | Last results, reaction, stance                                                                                                | `earnings.json` (task 07)          |
| `/n TICKER`     | Latest headlines mentioning the company                                                                                       | cached RSS headlines               |
| `/port`         | Portfolio analytics: risk contribution vs weight, factors, VaR, stress tests                                                  | `risk.json`                        |
| `/dvd TICKER`   | Dividend history and yield                                                                                                    | yfinance on cache miss             |

Rules:

- **Cache first.** Read `out/*.json`, the lifecycle cache and the price cache
  (task 11 creates a proper one; until then use what exists). Go to the
  network only on a cache miss, with a short timeout, and say in the reply
  how old the data is: `as of 2026-11-26 15:30`.
- **Unknown ticker** → the three closest symbols from the universe.
- Every reply ends with a one-line timestamp and source. No investment
  advice language in terminal replies; they are facts.
- `/gp` charts: use matplotlib if available (on the phone it installs from
  apt as `python3-matplotlib`; check it works in proot Ubuntu). Send with
  `sendPhoto`. If matplotlib is missing, reply with a text block of key
  levels instead, and report this in the summary. Keep images small (≤
  200 KB).
- Add every command to the help registry (task 04) with group `Terminal`,
  and update `set-menu`.

### Optional: `/ask TICKER question`

The one command that uses Claude: a short headless call with the cheapest
model in config (`terminal.ask_model`), `--max-turns 6`, Read and WebSearch
only, answering in ≤ 120 words with sources. Off by default
(`terminal.ask_enabled: false`), capped at `terminal.ask_daily_limit`
(default 5). The reply states that it used Pro usage. Set `MS_HEADLESS=1`
for this call so `CLAUDE.md` Part A applies.

## Answering in seconds, not 15 minutes

Today Telegram commands are read by `portfolio.py poll` every 15 minutes, so
a terminal command could wait up to 15 minutes for an answer. Add
`python3 scripts/portfolio.py listen`:

- long-polls Telegram `getUpdates` with `timeout=50`, one idle connection,
  answering commands as they arrive;
- runs only inside `terminal.listen_hours` (default `"07:00-23:30"` IST),
  then exits;
- uses a lock file so only one listener or poller handles updates at a time
  (two consumers of `getUpdates` lose messages); `poll` must skip while
  `listen` holds the lock;
- reconnects with backoff on network errors and exits cleanly on SIGTERM.

Start it from Termux:Boot and from a cron line at 07:00 (document both in
`docs/setup.md`). Measure and report its battery and data cost over an hour
if you can run it on the phone; if not, say so.

## Tests (critical tier, fixtures only, no network)

1. `terminal_commands_answer_from_cache_without_network` — every command
   with fixture files and the network mocked to fail.
2. `terminal_unknown_ticker_suggests_closest`
3. `terminal_reply_fits_one_message_and_has_timestamp`
4. `terminal_never_calls_claude_except_ask`
5. `terminal_ask_respects_flag_and_daily_limit`
6. `rv_peers_are_same_industry`
7. `eqs_presets_match_value_and_results_modules`
8. `gp_falls_back_to_text_without_matplotlib`
9. `listen_and_poll_never_run_together` (lock file)
10. `listen_exits_outside_listen_hours`
11. `terminal_commands_are_in_the_help_registry`

## Do not do these

- Do not install REA or any decompiler, and do not fetch or analyse any
  Bloomberg software.
- Do not add a paid data source.
- Do not put opinions or buy/sell wording in terminal replies.
- Do not let `listen` mutate data on a `reader` device.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/portfolio.py listen    # then send /des RELIANCE, /wei, /port
```

Report response time per command, which commands needed the network, and
whether charts work on the phone.

## Deliver

Full implementation, tests and output, changelog, and doc updates per the
`CLAUDE.md` impact map: a new `docs/terminal.md` (every command with an
example reply), linked from `README.md`; `docs/reference.md`;
`docs/setup.md` (listener start-up); `docs/operations.md` (lock file,
listener troubleshooting).