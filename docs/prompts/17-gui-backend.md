# Task 17 — Sentinel Desk, part 1 of 3: the local API server

Prerequisite: `CLAUDE.md` Part B rules. Branch `v10` (HEAD `0150f05`,
v3.24). New version: **v3.25**. Parts 2 and 3 (tasks 18 and 19) build the
frontend on this API. **Build no UI in this task**, beyond a plain
placeholder `index.html` that says the frontend is not built yet.

Run it as: `read CLAUDE.md, then docs/prompts/17-gui-backend.md, then do the task`.

First copy `docs/prompts/gui-design-spec.md` to `docs/gui-design.md`, and
link it from the docs index and the `docs/reference.md` file map. Read
sections 1 and 11 of it. Two rules drive this API:

- **Python computes and the GUI only formats.** Every number the UI shows
  must arrive already computed in an endpoint's JSON.
- **Writes go through the same code path as Telegram.**

---

## Why this shape

- **No new pip dependency.** The server uses the standard library:
  `http.server.ThreadingHTTPServer`, `json`, `sqlite3`, `subprocess`.
  FastAPI and similar would add compiled packages to the phone's proot.
- **One process.** It serves the JSON API and the built frontend
  (`gui/dist/`, added in task 18). Node is needed only to *build* the
  frontend, on the Mac.
- **The same modules the pipeline uses.** Load scripts with the repo's
  `_load_script` pattern, cached by file mtime, so a self-update's new code
  is picked up on the next request without a restart.
- **The writer/reader rule stays.** On a reader device every write endpoint
  returns 403 with `portfolio.READER_MSG` (as plain text) and
  `"role": "reader"`.

## Files

- `scripts/gui_server.py`: the server. Its CLI:
  `serve [--port N] [--open]`, `token`, `routes`.
- `scripts/gui_api.py`: pure functions, one per endpoint. Each takes a
  `root` and returns a dict. No HTTP code inside, so the tests call them
  directly.
- `scripts/archive_reports.py`: daily snapshots so the GUI can show past
  reports (section E).
- `scripts/gui.sh`: starts the server and opens the browser on the Mac
  (`open`) or prints the URL on the phone.
- `gui/index.html`: a placeholder until task 18.
- Config:

```yaml
gui:
  host: "127.0.0.1"          # loopback only; anything else is refused at start
  port: 8765
  stale_hours: 26            # as-of stamp turns amber
  archive_days: 90
  job_timeout_min: 45
  log_tail_lines: 2000
```

Document every key in `docs/reference.md`.

---

## A. Security (localhost is not automatically safe)

A web page in any browser tab can send requests to `127.0.0.1`. Block all
of the following:

1. **Bind to loopback only.** If `gui.host` is not `127.0.0.1`, `::1` or
   `localhost`, exit with an error. For remote use, tell the owner to use an
   SSH tunnel (`ssh -L 8765:127.0.0.1:8765 phone`), and document it.
2. **Host header check** (stops DNS rebinding). Accept only
   `127.0.0.1:<port>`, `localhost:<port>` and `[::1]:<port>`. Anything else
   gets 421.
3. **Session token.**
    - At start, write 32 random bytes as hex to `out/gui_token` (mode 0600)
      and inject the token into `index.html` as
      `<meta name="sentinel-token">`.
    - Every `/api/` request must carry `X-Sentinel-Token`. Missing or wrong
      gets 401.
    - A custom header forces a CORS preflight. Answer every `OPTIONS` with
      403 and **no** CORS headers, so cross-origin pages can never call the
      API.
4. **Writes.** `POST` only, and only with `Content-Type: application/json`.
   Bodies over 64 KB get 413.
5. **No shell.** Jobs (section D) run from a fixed `argv` list. User input
   never becomes a shell string; ticker and name arguments are checked
   against `^[A-Za-z0-9&.\- ]{1,40}$`.
6. **Paths.** Log, file and photo endpoints take a *name*, matched against
   a whitelist regex, then resolved and checked to sit inside `out/` (or
   `out/archive/`). `..`, absolute paths and symlinks escaping `out/` get
    404.
7. **Response headers:**
    - `X-Content-Type-Options: nosniff`
    - `Referrer-Policy: no-referrer`
    - `Cache-Control: no-store` on `/api`
    - a CSP on HTML: `default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'`
8. **Secrets.**
    - Never return `.env` values, bot tokens, chat ids, `STATE_PASSPHRASE`
      or `out/gui_token`.
    - The config endpoint redacts any key whose name matches
      `token|secret|pass|key|chat_id`.
    - Errors return the exception type and a message trimmed to 200
      characters, never a traceback with paths (log the full one to stderr).

## B. Read endpoints (GET, all JSON)

Every response is
`{"ok": true, "as_of": "<ISO time of the newest source file>", "sources": [{"path", "mtime", "age_h", "stale"}], "data": {...}}`.
A missing file is `"data": null` with
`"reason": "<file> not written yet — <the command that writes it>"`. **Never
a 500 for a missing file.**

| Endpoint                                                    | Source                                                                                                                                                                                                                                                            | Notes                                                                                                                                                |
|-------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| `/api/status`                                               | device role, latest `CHANGELOG-v*.md` version, `git rev-parse --short HEAD`, `market_status.json`, `data/.run.lock` (PID alive?), `self_update.json`, `health_warnings.txt`, `telegram_consumer.lock` (listener alive?), last 5 `usage.jsonl` runs                | cheap; the sidebar polls it every 30 s                                                                                                               |
| `/api/today`                                                | composed: market status, per-market regime (live, mechanical, shadow breadth), report headline counts (ideas, value cards, near-misses), capital line, portfolio total and day P&L, open-call summary, next 5 events, live IPO count, health, Pro usage this week | one call for the Today screen                                                                                                                        |
| `/api/report/<india\|us\|weekly>?date=YYYY-MM-DD`           | `report.json`, `report_us.json`, `week_ahead.json` + `scorecard.json`, or `out/archive/<date>/`                                                                                                                                                                   | `date` absent means latest; include `archive_dates`                                                                                                  |
| `/api/idea/<ticker>`                                        | idea from the latest report, `charts.json` entry, `lifecycle.json` dossier, `research_cache/<T>.json`, `news.json` stories tagged with it, `pre_gate.json` line, `chart_shadow` row                                                                               | the inspector                                                                                                                                        |
| `/api/prices/<ticker>?range=3m\|6m\|1y\|2y`                 | `prices.frames()` OHLCV + 20/50/200 DMA computed in Python                                                                                                                                                                                                        | **no network** unless `?fetch=1`, which is allowed on any device and says so                                                                         |
| `/api/charts`                                               | `charts.json`                                                                                                                                                                                                                                                     |                                                                                                                                                      |
| `/api/calls?market=&status=&epoch=&limit=`                  | `data/calls.db` `calls` + `call_adjustments`                                                                                                                                                                                                                      | rows as dicts; distinct epochs listed                                                                                                                |
| `/api/calls/<id>`                                           | one call + adjustments + chart_shadow                                                                                                                                                                                                                             |                                                                                                                                                      |
| `/api/scorecard`                                            | `scorecard.json`                                                                                                                                                                                                                                                  |                                                                                                                                                      |
| `/api/attribution`                                          | `attribution.json` + `attribution.diagnose()`                                                                                                                                                                                                                     |                                                                                                                                                      |
| `/api/shadow`                                               | `shadow_review` output, as a dict, not text (add a function if it only prints)                                                                                                                                                                                    |                                                                                                                                                      |
| `/api/portfolio?live=0\|1`                                  | `portfolio.positions(with_prices=…)`, `_wallet_snapshot()`, `realized_summary()`, `annotate_ipo_windows()`                                                                                                                                                        | `live=1` fetches prices and is allowed on reader devices                                                                                             |
| `/api/ledger?kind=trades\|cash\|ipo\|all&voided=0\|1&n=200` | `portfolio.db` + `plan.py` `cash_txns`                                                                                                                                                                                                                            | **structured rows** with the same IDs `/list` shows (`T12`, `C4`, …; read `parse_id`/`entry_line` for the exact format), voided flag, linked cash id |
| `/api/tax?fy=`                                              | `plan.py taxbook` as a dict (refactor the printer to call a new `taxbook_data()`; the CLI output must stay byte-identical, so add a test)                                                                                                                         | Sec 112A allowance used and left, STCG/LTCG, crypto 115BBH                                                                                           |
| `/api/risk`, `/api/intl`, `/api/compliance`                 | `risk.json`, `intl.json`, `compliance.py status` as a dict                                                                                                                                                                                                        |                                                                                                                                                      |
| `/api/ipo`                                                  | `ipo.json`, `ipo_analysis.json` + the enriched gate results in `data/ipo_log.jsonl` (latest per name), `ipo_docs/index.json`, open applications, budget                                                                                                           |                                                                                                                                                      |
| `/api/ipo/why?name=`                                        | `ipo_doc.diagnose(name)` **without** `--fetch`                                                                                                                                                                                                                    | read-only                                                                                                                                            |
| `/api/value`                                                | `value_tranches` table + `value.py` show data as a dict                                                                                                                                                                                                           |                                                                                                                                                      |
| `/api/markets`                                              | `market_context.json`, `news.json`, `earnings.json`, `official.json`, NSE context block, events ahead                                                                                                                                                             |                                                                                                                                                      |
| `/api/pipeline?date=`                                       | `shortlist.json`, `pre_gate.json`, `analyst_brief.json` (summary counts and the brief's lines, not the whole blob), `lite_run.json`, `data/funnel.jsonl` (last 60 days), lessons (`lessons.py` parse + `check` result)                                            |                                                                                                                                                      |
| `/api/usage?n=60`                                           | `usage.jsonl`                                                                                                                                                                                                                                                     | per run and per stage                                                                                                                                |
| `/api/logs` and `/api/logs/<name>?tail=N`                   | `out/run_*.log`, `out/self_update.log`, `out/gui_jobs/*.log`                                                                                                                                                                                                      | name whitelist `^(run_[\w.-]+\|self_update\|job_[\w-]+)\.log$`                                                                                       |
| `/api/config`                                               | `config_loader.load()` flattened with `dotted_keys`; each key gets `value`, `default`, `source` (default/local), `editable` (key appears in `config.local.example.yaml`), `type`                                                                                  | redacted (A8)                                                                                                                                        |
| `/api/help`                                                 | `portfolio.COMMANDS`, `CLI_COMMANDS`, terminal codes                                                                                                                                                                                                              | the palette and form hints                                                                                                                           |
| `/api/file/<name>`                                          | `terminal_gp_*.png`, plan chart images                                                                                                                                                                                                                            | image whitelist only                                                                                                                                 |

## C. Write endpoints (POST, JSON)

| Endpoint                                                                  | Does                                                                                                                                                                                                                                                                                                                                |
|---------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `/api/command` `{"text": "/buy RELIANCE 12 1418 invest"}`                 | Runs `portfolio.handle_rich(text, writer=role == "writer")`. Returns `{"html": <reply>, "photo": <name or null>}`. Only commands in `COMMANDS`, IPO commands and terminal codes are accepted; anything else gets 400. Rate limit: 10 a minute.                                                                                      |
| `/api/plan/buy` `{"ticker","qty","price","purpose"}` and `/api/plan/sell` | Fees, tax, size and wallet effect **before** registering. It reuses `plan.py buy\|sell` logic as a dict (refactor the printer the same way as taxbook). Read-only, so it runs on readers too.                                                                                                                                       |
| `/api/ledger/void` `{"id": "T12", "confirm": false\|true}`                | `confirm:false` returns the preview text (`delete_entry(confirm=False)`); `confirm:true` voids. Writer only.                                                                                                                                                                                                                        |
| `/api/ledger/restore` `{"id"}`, `/api/ledger/undo` `{}`                   | Writer only.                                                                                                                                                                                                                                                                                                                        |
| `/api/config/local` `{"key","value"}`                                     | Only `editable` keys. The value must parse to the default's type. Writes `config.local.yaml` atomically (temp file + rename) after copying the old file to `config.local.yaml.bak`. Returns a unified diff. Writer or reader (config is per device). Add a note in the response that comments in `config.local.yaml` are rewritten. |

Every write appends one line to `data/gui_audit.jsonl`: time, endpoint, the
command text or key, result status. Never the request headers. Keep the
last 2000 lines.

## D. Jobs (run scripts from the GUI)

`POST /api/jobs` `{"job": "<name>", "confirm": "<phrase or null>"}`.
`GET /api/jobs` lists jobs. `GET /api/jobs/<id>` returns the status.
`GET /api/jobs/<id>/stream` is Server-Sent Events of new log lines, with a
heartbeat every 15 s.

The whitelist, with a fixed `argv` for each:

| Job                                                                                 | argv                                               | Confirm phrase    | Notes                    |
|-------------------------------------------------------------------------------------|----------------------------------------------------|-------------------|--------------------------|
| `run_india`                                                                         | `bash scripts/run_daily.sh --force`                | `spend-pro-usage` | sends Telegram, uses Pro |
| `run_us`                                                                            | `bash scripts/run_us.sh --force`                   | `spend-pro-usage` | same                     |
| `run_weekly`                                                                        | `bash scripts/run_weekly.sh`                       | `spend-pro-usage` | same                     |
| `tests`                                                                             | `python3 tests/run_tests.py`                       | none              |                          |
| `tests_critical`                                                                    | `python3 tests/run_tests.py --critical-only`       | none              |                          |
| `doctor`                                                                            | `bash scripts/doctor.sh`                           | none              |                          |
| `docs_check`                                                                        | `python3 scripts/docs_check.py`                    | none              |                          |
| `self_update_dry`                                                                   | `bash scripts/self_update.sh --dry-run`            | none              |                          |
| `market_calendar`                                                                   | `python3 scripts/market_calendar.py status`        | none              |                          |
| `state_status`                                                                      | `python3 scripts/state.py status`                  | none              |                          |
| `official_status`, `nse_mcp_status`, `prices_status`, `usage_show`, `lessons_check` | their `status`/`show`/`check`                      | none              |                          |
| `ipo_docs`                                                                          | `python3 scripts/ipo.py docs`                      | none              | downloads PDFs           |
| `ipo_why_fetch`                                                                     | `python3 scripts/ipo_doc.py diagnose NAME --fetch` | none              | NAME checked by A5       |
| `resend`                                                                            | `python3 scripts/send_telegram.py resend`          | `send-telegram`   |                          |

Rules:
- One job of each name at a time.
- Refuse `run_*` while `data/.run.lock` names a live PID.
- Each job is killed after `gui.job_timeout_min`.
- Output goes to `out/gui_jobs/job_<id>.log` (keep the last 50 jobs).
- The exit code is recorded.
- Jobs keep running if the browser closes.
- On reader devices only the read-only jobs run (tests, doctor, docs_check,
  status jobs). The rest get 403.

## E. Report archive

- `scripts/archive_reports.py` copies the day's `report.json`,
  `report_us.json`, `week_ahead.json`, `scorecard.json`,
  `ipo_analysis.json`, `charts.json` and `pre_gate.json` into
  `out/archive/<YYYY-MM-DD>/`, and deletes folders older than
  `gui.archive_days`.
- Call it at the end of `run_daily.sh`, `run_us.sh` and `run_weekly.sh`,
  through the existing `stage` helper. It must never fail a run
  (`|| true`).
- No backfill: history starts from the first run after this change. Say so
  in the docs.

## F. Static serving

- Serve `gui/dist/` when it exists, else `gui/index.html` (the placeholder).
- SPA fallback: any non-`/api` GET without a file extension returns
  `index.html`.
- `/assets/*` gets long cache headers (the files are hashed).
- `gui/dist/` is **committed** (task 18 builds it), so the phone gets the
  GUI by self-update with no Node.

## G. Robustness

- SQLite: open read connections with `?mode=ro` URIs and
  `timeout=5`. Writes go only through the existing module functions.
- A slow endpoint must not block others (threaded server). Wrap each
  handler: an exception becomes JSON `{"ok": false, "error": …}` with 500,
  and never kills the server.
- `serve` writes its PID to `out/gui.pid`. A second `serve` on the same
  port exits with a clear message.
- Log one line per request to stderr: method, path without query values,
  status, ms.

## Tests (critical tier, no network, temp `root` with fixture files)

1. `gui_refuses_non_loopback_host`
2. `gui_rejects_foreign_host_header`
3. `gui_requires_token_and_denies_preflight`
4. `gui_write_needs_json_post`
5. `gui_log_name_traversal_is_404` (`..`, absolute, symlink)
6. `gui_command_whitelist_rejects_unknown`
7. `gui_reader_device_refuses_every_write_and_writer_jobs`
8. `gui_config_edit_only_example_keys_and_type_checked`
9. `gui_config_redacts_secrets`
10. `gui_missing_file_is_null_with_fix_command`
11. `gui_ledger_rows_match_list_ids` (same IDs as `list_entries`)
12. `gui_taxbook_cli_output_unchanged_after_refactor`
13. `gui_plan_buy_matches_cli_numbers`
14. `gui_void_preview_then_confirm`
15. `gui_job_argv_is_fixed_and_name_validated`
16. `gui_run_job_refused_while_run_lock_alive`
17. `gui_jobs_need_confirm_phrase`
18. `archive_keeps_n_days_and_never_fails_run`
19. `gui_audit_log_written_and_trimmed`
20. `gui_endpoint_shapes` (every GET in section B returns the envelope on a fixture root)

Advisory: `gui_server_starts_and_serves_index`. This one starts the server
on a free port, fetches `/` and `/api/status` with the token, then stops
it.

## Do not do these

- Do not add pip dependencies or a web framework.
- Do not bind anything but loopback, and do not add CORS headers.
- Do not compute money in the server in a new way. Reuse module functions;
  where only a printer exists, refactor it into a data function plus the
  printer.
- Do not let the GUI bypass `device_role`, the run lock, or the confirm
  phrases.
- Do not write `.env`, change `data/device_role`, or touch the state
  backups.
- Do not commit `out/`, `data/` or `config.local.yaml`.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/gui_server.py routes
bash scripts/gui.sh   # then, in another shell, with the printed token:
curl -s -H "X-Sentinel-Token: $(cat out/gui_token)" http://127.0.0.1:8765/api/status | python3 -m json.tool
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8765/api/status        # 401
curl -s -o /dev/null -w "%{http_code}\n" -H "Host: evil.example" http://127.0.0.1:8765/   # 421
python3 scripts/docs_check.py
```

Report:
- each endpoint's status on real data
- any endpoint whose data source was missing
- the time per endpoint (the slowest three)
- what you refactored into data functions
- anything not verified

## Deliver

- Full implementation (no TODOs), tests and their output, and
  `CHANGELOG-v3.25.md`.
- Docs:
    - `docs/gui.md` (new, user-facing): start, stop, the token, reader vs
      writer, SSH tunnel, what each job costs. Link it from the README and
      `docs/commands.md`.
    - `docs/gui-design.md`
    - `docs/reference.md`: file map, config, generated files
      (`out/archive/`, `out/gui_jobs/`, `out/gui_token`, `out/gui.pid`,
      `data/gui_audit.jsonl`)
    - `docs/commands.md`: `gui_server.py`, `gui.sh`, `archive_reports.py`
    - `docs/operations.md`: troubleshooting the server
- Commit message: plain and specific, with no Co-Authored-By or any Claude
  attribution.