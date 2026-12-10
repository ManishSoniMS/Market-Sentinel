# Task 12 — Safe self-update from git, and a faster run

Prerequisite: the development rules in `CLAUDE.md` Part B.

---

## Part A — Pull the latest code before every run, safely

### Why

The owner develops on a Mac and pushes to GitHub. The phone runs the
pipeline. Today the phone only gets new code when someone updates it by hand.
The owner wants every run to start with the latest code.

### The risk this must handle

Pulling code automatically onto the machine that produces the 07:15 report
means **a bad push can break the next morning's report**. So the update must
be safe by design, not just a `git pull` at the top of the script:

1. **Never lose the phone's data commits.** The phone itself commits and
   pushes `state/` (via `sync.sh`). It can have local commits the remote has
   not seen yet.
2. **Never run broken code.** If the new code fails the critical self-tests,
   the run must go back to the last code that passed and say so.
3. **Never get stuck in a merge conflict** with nobody there to resolve it.
4. **Never pull while another run is using the files.**

### Design: `scripts/self_update.sh`

Called as the **first** step of `run_daily.sh`, `run_us.sh` and
`run_weekly.sh`, before the self-test and before the calendar gate. Steps:

1. **Lock.** Take a lock file (`data/.run.lock`, with the PID). If another run
   holds it and that PID is alive, wait up to 10 minutes, then give up on the
   update (not the run) and log why. Remove stale locks whose PID is dead.
2. **Only on the writer.** If `data/device_role` is not `writer`, skip the
   update entirely (a laptop is where code is written, not where it is
   pulled). If the role file is missing, skip and add a 🔧 SYSTEM HEALTH line
   telling the owner to set it.
3. **Clean tree check.** If tracked files outside `state/` have local changes
   (someone edited code on the phone), skip the update, keep running the
   local code, and report which files are dirty. Never stash or discard
   them.
4. **Fetch** `origin` with a 60-second timeout. Offline → skip the update,
   run the current code, one log line. Not an error.
5. **Branch.** Only update from the branch named in config
   `self_update.branch` (default `main`). Never switch branches.
6. **Fast-forward if possible** (`git merge --ff-only origin/<branch>`).
7. **If it cannot fast-forward**, check what the local-only commits touch
   (`git log origin/<branch>..HEAD --name-only`). If **every** one touches
   only `state/`, rebase them onto `origin/<branch>`. `state/` is written only
   by the phone and code only by the Mac, so this cannot conflict. If any
   local-only commit touches anything else, or the rebase fails, abort it,
   keep the current code, and send a 🔧 SYSTEM HEALTH warning naming the
   commits.
8. **Dependencies.** If `requirements.txt` changed in the pulled range, run
   `pip install -r requirements.txt` in the venv. If that fails, roll back
   (step 10).
9. **Verify the new code**: run the **critical** self-tests. If they pass,
   record the commit in `data/.last_good_commit`.
10. **Roll back on failure**: if the tests fail, `git reset --hard` to
    `data/.last_good_commit`. That file is only ever written after step 9
    passed, and the reset only affects tracked code, since `data/` and `out/`
    are gitignored. Re-run the critical tests on the old code, send a Telegram
    alert (`⚠️ New code failed its self-tests — running the previous version
    <short sha>. Failing tests: …`), and continue the run on the old code.
    While the remote head equals the commit that failed, the next run skips
    straight to the old code instead of retrying it every time.
11. **Report** one line in the run log and, when the code changed, one line
    in the Telegram report: `🔄 Updated to <sha> "<subject>"`.

Config:

```yaml
self_update:
  enabled: true
  branch: "main"
  fetch_timeout_s: 60
```

### Personal values must not live in tracked config

`config.yaml` is tracked. If the owner sets `capital.investable_inr` or slab
rates in it on the phone, the next pull either conflicts or (if he set them
on the Mac) publishes his finances to GitHub. Add a **gitignored
`config.local.yaml`**, deep-merged over `config.yaml` by every config loader.
Grep for every place `config.yaml` is loaded (Python and the `grep`/`awk`
reads in the shell scripts) and route them through one loader. Move these
keys' recommended home to the local file, with an example
`config.local.example.yaml` (tracked, placeholders only):
`capital.investable_inr`, `capital.reserve_pct`,
`costs.tax.nonequity_etf_short_pct`, `costs.tax.intraday_slab_pct`,
`intl.broker.*`. `doctor.sh` should report which local overrides are active
(keys only, never values).

### Make the backup actually run

`state/` in the repo currently holds only `calls.sql`: no encrypted
portfolio, no compliance snapshots, no lessons file. `STATE_PASSPHRASE` and
`device_role` are unset. Do not set them. Instead:

- in the daily Telegram report, while either is missing on the writer, add a
  🔧 SYSTEM HEALTH line: `Your holdings are not backed up: set
  STATE_PASSPHRASE in .env and run: echo writer > data/device_role`;
- `data/nse_holidays.csv` is gitignored, so a fresh clone runs on NSE
  holidays. Move it to a tracked path (`calendar/nse_holidays.csv`),
  update every reader, and keep the advisory test pointed at the new path.

## Part B — Make the run faster

### Step 0 — measure, don't guess

Read `out/usage.jsonl` (task 11 writes it). Print the 5 slowest stages per
run type, averaged over the last 10 runs, and paste that table in the
summary. **Fix the stages that table names, slowest first.** Then re-measure
with two forced runs and paste before/after.

### Known causes, confirmed by reading the code

1. **The price cache is bypassed in 19 places.** `pricecache.py` exists, but
   these still call Yahoo directly: `attribution.py` (×2), `costs.py`,
   `earnings.py`, `intl.py`, `lifecycle.py`, `plan.py`, `compliance.py`,
   `risk.py`, `screener.py` (×2), `tracker.py` (×4), `portfolio.py` (×3),
   `scorecard.py`, `terminal.py`. Several are **inside loops, one download per
   ticker**. Route every daily price read through the cache's single entry
   point, with one batched fetch for all symbols a stage needs. Leave
   `lifecycle.py`'s fundamentals calls and `terminal.py`'s dividends alone,
   since those are not daily prices. FX and index symbols (`USDINR=X`,
   `INR=X`, `^NSEI`) go through the cache too.
2. **The entry-timing check downloads prices again for every call ever
   made, every week.** `attribution.py` loops over every triggered call
   (about 90 now) and downloads each one's history separately, even though a
   closed call's day-one move and worst drawdown can never change. This grows
   with history, which is why runs get slower over time. Compute those figures
   **once**, when a call closes, store them (add `day1_pct` and `mae_pct`
   columns to `calls` through the migration list, or a small cache file), and
   only compute open calls each week. Backfill the existing closed calls once.
3. **Lifecycle dossiers are fetched one company at a time.** Each costs
   about five Yahoo requests. Use a small thread pool (`lifecycle.workers`,
   default 4) with a polite pause between requests, and keep the existing
   caches. On a 429 or a block, back off and fall back to one worker. Measure
   the Sunday full-universe build before and after.
4. **The self-test runs at the start of every run.** Measure how long it
   takes on the phone. If it is under 10 seconds, leave it alone. If it is
   longer, find the slowest tests (`--profile`, add it if missing) and speed
   those up. Do **not** drop tests from the run.

Use the `ab_check.sh` from task 11 to prove the deterministic outputs
(shortlist, regimes, lifecycle values, value screen, funnel) are unchanged
after each fix.

## Tests (critical tier, fixtures only)

1. `self_update_fast_forwards_clean_tree` (a temp git repo with a bare
   "origin")
2. `self_update_rebases_state_only_local_commits`
3. `self_update_refuses_when_local_commits_touch_code`
4. `self_update_skips_on_dirty_code_files_and_never_stashes`
5. `self_update_rolls_back_when_new_code_fails_tests`
6. `self_update_does_not_retry_a_known_bad_head`
7. `self_update_skips_on_reader_device_and_when_offline`
8. `run_lock_blocks_concurrent_update_and_clears_stale_locks`
9. `config_local_overrides_merge_over_tracked_config`
10. `every_config_reader_uses_the_shared_loader` (source check, Python and
    shell)
11. `no_direct_daily_price_downloads_outside_the_cache` (source check with an
    allowlist for fundamentals and dividends)
12. `closed_call_timing_is_computed_once_and_stored`
13. `lifecycle_parallel_build_matches_sequential` (mocked fetcher)

## Do not do these

- Do not pull on a `reader` device, switch branches, force-push, or discard
  local changes.
- Do not set `STATE_PASSPHRASE` or `device_role` yourself.
- Do not put any personal value into a tracked file.
- Do not remove tests from the run to save time.

## Verify

```bash
python3 tests/run_tests.py
bash scripts/self_update.sh --dry-run    # add this flag: prints the decision only
python3 scripts/usage.py show
bash scripts/ab_check.sh
```

Then, in a scratch clone, simulate: a fast-forward, state-only local commits,
a code commit on the phone, a push that fails tests. Paste what happened in
each case.

## Deliver

Full implementation, tests and output, the before/after timing table,
`CHANGELOG-vX.Y.md`, and doc updates per the `CLAUDE.md` impact map:
`docs/operations.md` (self-update, rollback, local config, lock file),
`docs/setup.md` (config.local.yaml, device role), `docs/reference.md`.