# v3.17 — Sentinel Terminal: terminal-style commands from free data

**Epoch: unchanged (`v2.7`).** Nothing here changes which ideas get
published, so `ruleset_version` is not bumped.

## Scope decision (from the task)

The task asked not to reverse-engineer Bloomberg software and not to install
REA. Neither was done: no Bloomberg software was fetched or examined, no
decompiler or Node.js dependency was added, and no paid data source was
added. What was built is the part that makes a terminal useful: a short code
returns a dense, dated answer in seconds, from data the project already
collects.

## What changed

- **`scripts/terminal.py` (new).** `/des`, `/fa`, `/rv`, `/gp`, `/hp`,
  `/eqs`, `/wei`, `/most`, `/eco`, `/ern`, `/n`, `/port`, `/dvd`, answered by
  Python from local caches. Every reply ends with `as of <time> · <source>`,
  fits one message (an over-long reply is trimmed and its `<pre>` closed),
  and uses no buy or sell wording. An unknown symbol returns the three
  closest symbols in the universe.
- **`/ask TICKER question` (new, off by default).** The only command that
  calls Claude: cheapest model, `--max-turns 6`, `Read` and `WebSearch`
  only, `MS_HEADLESS=1`, `ANTHROPIC_API_KEY` removed from the environment,
  capped by `terminal.ask_daily_limit`, and the reply says it used Pro
  usage. The call is counted before it runs, so a crash cannot loop.
- **`scripts/pricecache.py` (new) and a screener hook.** Task 11's price cache
  does not exist yet, so this is the minimum needed: the screener keeps the
  close and volume it already downloads in `out/price_cache.json` (about a
  year per name, atomic write). A name that is not cached is fetched once
  with a 10-second timeout and merged in; the reply says so. Replace it when
  task 11 lands.
- **`/gp` charts.** matplotlib (Agg backend) when importable, image at most
  200 KB (the DPI steps down until it fits), sent with `sendPhoto`. Without
  matplotlib the reply is the averages and the nearest swing support and
  resistance as text.
- **`portfolio.py listen` (new).** Long-polls `getUpdates` with
  `timeout=50`, runs only inside `terminal.listen_hours`, then exits;
  reconnects with 2 to 60 second back-off; exits cleanly on SIGTERM.
- **One consumer of updates.** `poll` and `listen` share a flock-based lock,
  `out/telegram_consumer.lock`. `poll` skips while `listen` holds it; a second
  `listen` exits. The operating system drops the lock when the holder dies,
  so a crash cannot wedge it.
- **Reader safety.** On a reader device `listen` answers the read-only
  terminal commands and `/help`, refuses everything else with the reader
  message, never opens the ledger database, and keeps its offset in
  `out/listen_offset.json`.
- **Help registry and menu.** All commands are in `portfolio.COMMANDS`
  under a new `Terminal` group, so `/help`, `/help NAME` and `set-menu`
  carry them. **Re-run `python3 scripts/portfolio.py set-menu`.**
- **Config.** New `terminal:` block (`ask_enabled`, `ask_model`,
  `ask_daily_limit`, `listen_hours`).

## Tests

New critical tests (fixtures and temp dirs only, network patched to fail):
`terminal_commands_answer_from_cache_without_network`,
`terminal_unknown_ticker_suggests_closest`,
`terminal_reply_fits_one_message_and_has_timestamp`,
`terminal_never_calls_claude_except_ask`,
`terminal_ask_respects_flag_and_daily_limit`, `rv_peers_are_same_industry`,
`eqs_presets_match_value_and_results_modules`,
`gp_falls_back_to_text_without_matplotlib`,
`listen_and_poll_never_run_together`, `listen_exits_outside_listen_hours`,
`terminal_commands_are_in_the_help_registry`, plus
`terminal_cache_miss_fetches_once_and_says_so`,
`price_cache_round_trip_and_screener_fills_it` and
`listen_reader_device_never_writes_the_ledger`. The advisory
`gp_chart_renders_when_matplotlib_present` shows under SYSTEM HEALTH on a
machine without matplotlib. The existing
`help_registry_covers_every_handled_command` now counts the terminal
commands as handled.

## Known limits (data the project does not have)

- No EBITDA in the dossier: `/fa` shows operating margin and says so.
- `/gp` and `/des` ranges use closing prices (the cache holds close and
  volume, not highs and lows).
- `/most`, `/eqs near52wlow` and `/gp` cover the screened universe only, and
  are as fresh as the last morning scan.
- `/n` searches the headlines already fetched (about 60), so a quiet
  company shows none.
- `/ern` stance exists only for companies the analyst covered in the latest
  report.
