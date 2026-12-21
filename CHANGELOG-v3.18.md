# v3.18 — Safe self-update from git, personal config off GitHub, a faster run

**Epoch: unchanged (`v2.7`).** Nothing here changes which ideas get
published, so `ruleset_version` is not bumped. Prices come from the same
Yahoo data, adjusted the same way (`auto_adjust=True` everywhere before and
after); only where they are read from changed. One MEASUREMENT changed: see
"Entry timing" below.

## Part A — the phone pulls verified code before every run

- **`scripts/self_update.py` + `self_update.sh` (new)**, the first step of
  `run_daily.sh`, `run_us.sh` and `run_weekly.sh`, before the self-test and
  the calendar gate (via `scripts/lib_update.sh`). Run lock
  (`data/.run.lock`, the run's PID, 10-minute wait, stale locks cleared);
  writer device only; skip on uncommitted code changes (named, never stashed
  or discarded); fetch with a timeout and no password prompt; only
  `self_update.branch`; fast-forward, or rebase the phone's local commits
  only when every one touches nothing but `state/`; `pip install` when
  `requirements.txt` changed; the critical self-tests on the new code;
  rollback to `data/.last_good_commit` with a Telegram alert on failure, and
  `data/.bad_commit` so a known-bad head is not re-tried every run. A
  leftover rebase or merge from a crashed run is aborted first.
- **The run restarts itself on new code** (`exec`, same PID, so the lock
  stays held), so the new run script is used and not only the new Python.
  `MS_SELF_UPDATED` stops a loop and makes the weekly catch-up inside the
  daily run skip a second update.
- **`sync.sh push` no longer rebases onto a head that just failed its
  self-tests**, which would have put the broken code straight back under the
  next run. The state commit waits locally until a fixed push arrives.
- **Reports:** `🔄 Updated to <sha> "<subject>"` when the code changed; the
  self-update's warnings and the rollback alert under 🔧 SYSTEM HEALTH;
  `send_telegram.py alert` sends the immediate rollback message.
- **`bash scripts/self_update.sh --dry-run`** prints the decision only.
- **`doctor.sh`** shows the dry-run decision, the last verified commit and a
  known-bad commit.

## Personal values off GitHub: `config.local.yaml`

- **`scripts/config_loader.py` (new)** is now the only config reader. Every
  Python loader (19 modules) and every shell read (`MODEL`, `FALLBACKS`,
  `lite_max_turns` in the three run scripts, the doctor's feed check) goes
  through it. It deep-merges the gitignored `config.local.yaml` over
  `config.yaml`. A local file that exists but cannot be parsed raises,
  instead of silently running on the tracked tax defaults.
- **`config.local.example.yaml` (new, tracked, placeholders only):**
  `capital.investable_inr`, `capital.reserve_pct`,
  `costs.tax.nonequity_etf_short_pct`, `costs.tax.intraday_slab_pct`,
  `intl.broker.*`. config.yaml's comments now point there.
- **The self-test ignores the local file** (`MS_IGNORE_LOCAL_CONFIG=1`), so
  the phone and the Mac agree on whether the code is correct.
- **`doctor.sh`** lists the overridden keys (never values) and fails if
  `config.local.yaml` is tracked.

## Backups that actually run

- **Daily report:** while `data/device_role` is missing, or the writer has
  no `STATE_PASSPHRASE`, a 🔧 SYSTEM HEALTH line says `Your holdings are not
  backed up: set STATE_PASSPHRASE in .env and run: echo writer >
  data/device_role`. Neither value was set by this change.
- **`calendar/nse_holidays.csv` (tracked, moved from the gitignored
  `data/`).** A fresh clone ran the full pipeline on NSE holidays.
  `market_calendar.load_holidays()` reads `calendar/` and then the optional
  device-local `data/` copy; the advisory holiday test checks the tracked
  file alone.

## Part B — a faster run

Measured first (`python3 scripts/usage.py show` now prints this table):

```
slowest stages, india (avg of last 10 runs):
  screener                 avg   54.0s  max  173.0s  (9 runs)
  lifecycle_build          avg   33.9s  max   83.0s  (9 runs)
  earnings_scan            avg   30.4s  max   47.0s  (9 runs)
  send_telegram_daily      avg   18.7s  max  130.0s  (9 runs)
  portfolio_poll           avg   16.6s  max   42.0s  (9 runs)
```

(`out/usage.jsonl` holds India runs only; no US or weekly run has been
logged yet.)

- **One price entry point.** `prices.frames()` / `prices.last_close()` serve
  every daily price read: tracker (4 sites), portfolio (3), attribution (2),
  screener index and commodity context (2), earnings, costs, intl,
  compliance, plan, risk, scorecard. Batched (one request per 50 names), a
  one-time fetch from `start` when the store does not reach back that far,
  one retry for names that come back empty, and a cross-process freshness
  window (`price_cache.fresh_minutes`, 20): a name refreshed by an earlier
  stage of the same run costs no request. `earnings_scan` used to
  re-download six months of the whole universe the screener had just
  stored. `last_close()` refuses a close older than 7 days, which is what
  the old `period="5d"` reads did. Left alone, by the task's rule:
  lifecycle's dossier fetch (fundamentals plus 10-year history, its own
  cache) and `/dvd` dividends.
- **Entry timing is computed once per closed call.** New `calls` columns
  through the tracker's migration list: `day1_pct`, `mae_pct`, `mfe_pct`,
  `timing_days`. The tracker fills them when it closes a call (it already
  holds the bars); `attribution.py` backfills closed calls that lack them,
  once, and afterwards downloads only open calls, in one batched read. It
  used to download every triggered call's history separately every week.
  **Measurement change:** a closed call's window now ends on its close day.
  Before, MAE and MFE ran from the trigger to *today*, so a call closed
  months ago kept changing as the stock moved after the exit. Measured on a
  copy of the real ledger (91 triggered calls, 88 closed): day-one figures
  identical (avg −0.72%, 70.3% red on day one); **avg MAE −17.76% → −6.76%,
  avg MFE 15.42% → 6.66%**, because post-exit moves are no longer counted.
  The next weekly review will show the new, smaller figures. The
  patient-entry rule in config.yaml cites "avg MAE −11.66%" from the old
  method; its evidence was day-one red, which is unchanged. The backfill
  took 4.2 s and 5 batched requests; the next run 0.3 s.
- **Lifecycle dossiers in parallel:** `lifecycle.workers` (4) with
  `lifecycle.request_pause_s` (0.3) per worker; a 429/rate-limit error drops
  the remaining names to one worker after a pause. Results are assembled in
  input order, so `lifecycle.json` is identical to a sequential build. The
  Sunday universe build keeps saving every 25 names (resumable).
- **`portfolio.py poll` no longer long-polls.** `getUpdates` was called with
  `timeout=10`, so every run with no new message waited 10 s: the 11 s
  floor in the table above. It is a short poll now (`timeout=0`); live
  replies are the listener's job.
- **`send_telegram_daily`:** not changed. Its median is about 3 s; the
  average comes from two runs (62 s, 130 s) with no error logged, i.e.
  network latency to Telegram, which nothing here can remove.
- **Self-test:** `--profile` prints the slowest tests. The new git-fixture
  tests build one template repo per suite run and copy it, fetch from the
  "mac" repo directly instead of pushing through a bare origin, and
  `self_update.run()` itself uses fewer git calls; the lifecycle pool's
  polite pause applies only to the real network fetcher, not to test mocks.

## Before and after: two forced India runs (Mac, 2026-12-10)

| Stage               | Before (avg, last 10 ok runs) | Run 1 | Run 2 |
|---------------------|-------------------------------|-------|-------|
| screener            | 47.6 s                        | 0 s   | 0 s   |
| lifecycle_build     | 30.7 s                        | 3 s   | 3 s   |
| earnings_scan       | 29.6 s                        | 25 s  | 29 s  |
| send_telegram_daily | 23.2 s                        | 95 s  | 32 s  |
| portfolio_poll      | 20.2 s                        | 31 s  | 31 s  |
| all Python stages   | 162 s                         | 163 s | 100 s |
| Claude              | 211 s                         | 182 s | 150 s |
| wall time           | 507 s                         | 363 s | 266 s |

The screener shows 0 s because it had already run today (the A/B check
and the first forced run), so `screener.py` exits early; the lifecycle
build reused today's cache. Those two rows show the best case, not a cold
morning. The A/B check gives the cold figures: screener 88 s → 84 s
(41 s India-only), lifecycle build on an empty cache 73 s → 24 s.
`earnings_scan` did not get faster. `send_telegram_daily` and
`portfolio_poll` were slower than before: both are single Telegram API
calls, and both were slow in the same runs, which points at Telegram
latency from this network; not verified (see the session report).

## Tests

New critical tests (temp folders and fixtures only):
`self_update_fast_forwards_clean_tree`,
`self_update_rebases_state_only_local_commits`,
`self_update_refuses_when_local_commits_touch_code`,
`self_update_skips_on_dirty_code_files_and_never_stashes`,
`self_update_rolls_back_when_new_code_fails_tests`,
`self_update_does_not_retry_a_known_bad_head`,
`self_update_skips_on_reader_device_and_when_offline`,
`run_lock_blocks_concurrent_update_and_clears_stale_locks`,
`run_scripts_self_update_before_selftest_and_gate`,
`config_local_overrides_merge_over_tracked_config`,
`every_config_reader_uses_the_shared_loader`,
`backup_health_line_while_role_or_passphrase_missing`,
`no_direct_daily_price_downloads_outside_the_cache`,
`price_frames_serve_fresh_names_without_a_request`,
`closed_call_timing_is_computed_once_and_stored`,
`lifecycle_parallel_build_matches_sequential`,
`poll_does_not_long_poll_telegram`.

The git tests shell out to `git` against throwaway repositories, so the one
that spawns a process directly is on the meta-test's fixture allowlist with
its reason. They need `git` installed, which state sync already requires.

## Second issue found, not fixed (owner's decision)

- **`out/market_context.json` is tracked** although `out/` is gitignored
  (force-added in an earlier commit; the Mac's "Update market context and
  call ledger snapshot" commits keep updating it, and they also commit
  `state/calls.sql`, which is meant to be written by the phone only). Every
  run rewrites it, so on the phone it is always "modified". The self-update
  treats `out/` as runtime (like `state/`) and carries such changes across
  with `--autostash`, so this does not block updates. But a Mac commit that
  changes it while the phone's copy is also modified can make the
  fast-forward fail (reported under SYSTEM HEALTH, current code kept).
  Recommended: `git rm --cached out/market_context.json` from the Mac, and
  stop committing `state/` from the Mac. When that commit reaches the phone,
  the phone's own modified copy collides with the deletion once; if the
  report then says the fast-forward failed, run
  `git checkout -- out/market_context.json` on the phone (the file is
  rewritten by the next screener run anyway).
