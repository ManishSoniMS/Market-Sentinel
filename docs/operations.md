[← Back to README](../README.md)

# Operations and troubleshooting

- [Run the doctor first](#run-the-doctor-first)
- [Troubleshooting](#troubleshooting)
- [Noisy but harmless](#noisy-but-harmless)
- [What a failed run does](#what-a-failed-run-does)
- [The self-test suite](#the-self-test-suite)
- [State sync](#state-sync)
- [The Telegram listener and its lock](#the-telegram-listener-and-its-lock)
- [Running on a laptop as a reader device](#running-on-a-laptop-as-a-reader-device)
- [Resource use](#resource-use)
- [Routine maintenance](#routine-maintenance)

---

## Run the doctor first

Before investigating anything, run this. It checks every requirement and
prints the exact fix next to each ❌.

```bash
proot-distro login ubuntu          # if not already inside Ubuntu
cd ~/market-sentinel && bash scripts/doctor.sh
```

It covers: environment and OS, Python packages, network and certificates,
secrets present, **live Telegram delivery**, Claude CLI and auth, absence of
`ANTHROPIC_API_KEY`, universe files, news feeds, the self-test suite, the
portfolio ledger, git and device role, and the scheduler.

Two results need interpreting:

**`self-test FAILED`** — the code is wrong, not the setup. Run
`python3 tests/run_tests.py` and read the failures. Do not trust any report
until it is green.

**`⚠️` advisory lines** — setup and hygiene issues. Real, worth fixing, but
they never block a report and today's figures are unaffected.

---

## Troubleshooting

### The run says done but no message arrived

```bash
python3 scripts/send_telegram.py test      # proves delivery, names the fault
grep -i telegram out/run_$(date +%F).log   # the real API error
python3 scripts/send_telegram.py resend    # re-deliver the last report
```

Delivery failures exit non-zero and print the Telegram API response, so a run
can never claim success while the message silently vanished. This was once a
real three-day outage: the 4000-character splitter cut an HTML tag in half,
Telegram rejected the message, and the sender reported success. The chunker
now splits on line boundaries and there is a test asserting tags stay
balanced.

### The most common Android failures

These are the ones that explain "it works on my Mac but not the phone".

**1. Running in raw Termux instead of inside Ubuntu.** Termux's own Python
cannot install pandas or numpy from pip. Always `proot-distro login ubuntu`
first — the doctor detects this and says so explicitly.

**2. lxml build failure during `pip install`:**

```bash
apt install -y build-essential python3-dev libxml2-dev libxslt1-dev
```

**3. SSL or DNS errors inside proot:**

```bash
apt install -y ca-certificates
echo 'nameserver 8.8.8.8' > /etc/resolv.conf     # if DNS is broken
```

**4. The cron job "does nothing".** Two causes. Cron does not read
`.bashrc`, so the venv was never activated — the run scripts now self-activate
it, and a test enforces that. And `crond` must actually be running in Termux:

```bash
pgrep crond || crond
```

**5. MIUI killed Termux overnight.** Re-check Autostart permission, battery
"No restrictions", and lock Termux in Recents. See
[Setup Part 1](setup.md#part-1--prepare-the-phone).

### Other symptoms

| Symptom                                | Cause and fix                                                                                                                                                    |
|----------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `claude CLI cannot run at all`         | Not logged in on this machine. Run `claude`, choose "Log in with Claude account". Never set `ANTHROPIC_API_KEY`.                                                 |
| `claude analysis failed on all models` | Usage limit reached, or the model wrote invalid JSON. Check `out/run_<date>.log` for the raw output. The fallback chain already tried every configured model.    |
| `headlines=0`                          | RSS feeds blocked or offline. The report says `news_blind` and drops conviction a notch. Feeds are listed in `config.yaml`.                                      |
| A holding shows no price               | The ticker does not resolve. Fix with `/alias TICKER YAHOOSYM` or `/price TICKER VALUE`. Run `portfolio.py check` to list all unresolved.                        |
| US run exits immediately               | Normal — wrong slot, weekend or US holiday. `python3 scripts/market_calendar.py us_gate` prints the reason.                                                      |
| `SECRET LEAK: .env is tracked by git`  | `git rm --cached .env`, commit, **and rotate the bot token in @BotFather** — the old one is in history. `.gitignore` does not untrack an already-committed file. |
| `device role not set`                  | `echo writer > data/device_role` on the phone, `reader` on a laptop.                                                                                             |
| `STATE_PASSPHRASE missing`             | Add it to `.env`. Without it the portfolio dump cannot be encrypted, so backup is incomplete.                                                                    |
| Card says `Offer document not read` | `ipo.py docs` could not find or read the RHP (`not_found`, `download_failed`, `not_a_pdf`, `text_extraction_failed`; the reason is on the card and in `out/ipo_docs/<slug>/status.json`). Send `/ipo doc <NAME> <URL>` and it is picked up on the next run. `text_extraction_failed` usually means `pypdf` is missing: `pip install -r requirements.txt`. The verdict is capped at `NEUTRAL` until then. |
| Telegram commands answer only every 15 minutes | `portfolio.py listen` is not running. Start it (`python3 scripts/portfolio.py listen`), check the cron line from [setup](setup.md#part-6--schedule-it), and read the lock holder: `cat out/telegram_consumer.lock`. |
| `poll skipped` in the log              | Normal while `listen` is running: only one process may read Telegram updates (two lose messages). |
| `listen` exits at once                 | One of: `outside listen_hours` (it runs 07:00-23:30 IST), `another update consumer holds the lock` (a listener is already up, or `poll` is mid-run), or no `TELEGRAM_BOT_TOKEN`. |
| `/gp` replies with text, no image      | matplotlib is missing. `apt install python3-matplotlib` in proot Ubuntu. |
| A terminal command says `fetch failed` | The ticker is not in `out/price_cache.json` (the morning scan builds it) and the one-name Yahoo fetch timed out. Retry, or check the symbol with `/des`. |
| Ledger exists but is empty             | `portfolio.py poll` has not run since you messaged the bot. Run it now — Telegram drops unread updates after ~24h.                                               |

---

## Noisy but harmless

Things that look like errors and are not:

```
$BAGMANE.NS: possibly delisted; no price data found
['DUMMYHEG.NS']: possibly delisted; no price data found
[screen:IN] retrying 12 missing symbols... recovered 0/12
```

Dead tickers in the universe file. The screener retries, gives up, and
carries on with the other 440. To silence it, remove those rows from
`data/universe_india.csv`, or re-fetch:

```bash
python3 scripts/fetch_universe.py
```

```
[news] finance.yahoo.com: http 404, 0 entries -> 0 used
```

One dead feed out of seven. Six others returned 60 headlines between them.
Remove it from `news_feeds` in `config.yaml` if the line annoys you.

```
[calendar] US gate: SKIP — wrong slot
```

Correct behaviour. One of the two US cron slots always stands down.

---

## What a failed run does

A failed stage sends a ⚠️ Telegram error message rather than failing
silently, prints the last 25 log lines, and points you at the doctor.

Severity is deliberate:

| Failure                                    | Behaviour                                                                             |
|--------------------------------------------|---------------------------------------------------------------------------------------|
| **Critical self-test**                     | Nothing published. The arithmetic is wrong; a plausible report is worse than silence. |
| **Advisory self-test**                     | Report published, warning carried into it under 🔧 SYSTEM HEALTH.                     |
| Screener, tracker, Claude, delivery        | Run aborts, ⚠️ Telegram error, non-zero exit.                                         |
| Risk / intl / IPO / lifecycle / compliance | Warning logged, run continues. These enrich a report but do not define it.            |
| State sync                                 | Warning logged. Data stays safe locally and retries next run.                         |

Logs live in `out/run_*.log`, last 30 kept. The weekly job prunes them.

**State syncs only after every step succeeds**, so a failed run never commits
half-written history.

---

## Keeping the docs in step

```bash
python3 scripts/docs_check.py          # prints file:line — problem — fix; exit 1 on drift
bash scripts/install_hooks.sh          # optional: pre-commit runs docs_check + critical tests
```

`docs_check.py` verifies links and anchors (GitHub slug rule: each space is
one hyphen, so `## Part 1 — Prepare` is `#part-1--prepare`), that every
`config.yaml` key, script, CLI subcommand and Telegram command is documented,
that no doc hard-codes a test count, and that the current `ruleset_version`
appears in a changelog. `docs/prompts/` is excluded.

In a Claude Code development session a `Stop` hook
(`.claude/settings.json` → `scripts/hooks/docs_gate.sh`) sends the session back
to fix drift before it can finish. The cron analyst sets `MS_HEADLESS=1`, which
makes the hook exit immediately; `CLAUDE.md` Part A also forbids it editing
anything but its output files. The pre-commit hook is not installed
automatically; remove it with `rm .git/hooks/pre-commit`.

## The self-test suite

```bash
python3 tests/run_tests.py            # everything, ~2 seconds
python3 tests/run_tests.py plan       # only tests whose name matches
python3 tests/run_tests.py -v         # show every passing test
```

The suite has zero dependencies (no pytest to install on a phone), no network,
and they never touch your real data — anything needing a database builds a
throwaway one in a temp directory.

It exists because **every bug this system has shipped was silent**: a
cumulative counter that decreased, a geometry gate that failed open, an HTML
tag sliced in half, dollar prices written into rupee tax buckets. None raised
an exception at the point of damage.

So the rule is: anything touching **money** or **safety** gets a test, and
every past bug gets a test named after it so it cannot come back.

### Two severity tiers

**Critical** — the system computes wrong numbers or cannot deliver. The run
publishes nothing.

**Advisory** — setup, hygiene, environment. Never blocks a report; travels to
your phone with the actual fix instead.

A test may only be **critical** if it depends on code and config alone — not
on a data file, git state, the network, or the environment. That rule is
itself enforced by a test that reads the source of every critical test and
fails if it finds a forbidden dependency.

> This tiering exists because the first version of the suite blocked a morning
> report over a `.gitignore` problem, and a later version blocked one over a
> missing holiday CSV. Neither made a single number wrong. Matching the
> severity of the response to the severity of the fault is the whole point —
> over-blocking trains you to disable the check.

---

## State sync

Code lives in git; **your data must too.** The phone holds the only copy of
your track record and your hand-typed ledger.

Setup is [Part 7](setup.md#part-7--encrypted-state-backup). After that there
is nothing to do: the run scripts push automatically, and the Sunday job also
sends the encrypted dumps to Telegram as files — a third copy reachable from
any device.

### What is synced, and what never is

| Synced (`state/`)                                         | Never synced                                             |
|-----------------------------------------------------------|----------------------------------------------------------|
| `calls.sql` — track record, plain text so git can diff it | `.env` (token, passphrase)                               |
| `portfolio.sql.enc` — holdings, AES-256 encrypted         | `data/*.db` (live SQLite; copying mid-write corrupts it) |
| `compliance.sql.enc` — FA peak values, encrypted          | `out/`, universes, logs (all regenerable)                |
| `lessons.md` — the learning file                          |                                                          |

### Safety rails

- **Split-brain:** only a `writer` device pushes. A `reader` dumps locally and
  stops, so a laptop can never overwrite the phone's history.
- **Clobber guard:** `restore` refuses to replace a database that has *more*
  rows than the dump, and backs up the existing file first. `--force`
  overrides, deliberately.
- **Offline:** a failed push leaves data safe locally and retries next run.

### Manual commands

```bash
bash scripts/sync.sh push        # dump, encrypt, commit, push
bash scripts/sync.sh pull        # fetch and rebuild the databases
python3 scripts/state.py status  # what is dumped, when, how many rows
python3 scripts/state.py telegram  # send the encrypted dumps to yourself
```

---

## The Telegram listener and its lock

`portfolio.py poll` (cron, every 15 minutes) and `portfolio.py listen` (long
poll, answers in seconds) both read Telegram's `getUpdates`. Two readers lose
messages, because each acknowledges updates the other never saw. They share
one lock, `out/telegram_consumer.lock`, taken with the operating system's
file lock: it is released when the holder exits or crashes, so a dead
listener cannot leave it stuck.

- `poll` skips with `listener holds the update lock` while `listen` is up.
- A second `listen` waits up to 30 seconds (a `poll` may be mid-run), then
  exits with `another update consumer holds the lock`.
- The file's text says who holds it: `cat out/telegram_consumer.lock` shows
  `listen pid=... time`. If `listen` is wedged, `kill <pid>` (it exits
  cleanly on SIGTERM) and the next poll takes over.
- `listen` runs only inside `terminal.listen_hours` and then exits; cron
  starts it at 07:00. It reconnects after network errors with 2, 4, 8 ...
  60 second back-off.
- Run it on the phone only. On a `reader` laptop it answers read-only
  Terminal commands, refuses ledger commands with the reader message, and
  keeps its offset in `out/listen_offset.json` rather than the ledger
  database. It still competes with the phone for updates, so do not run both.

---

## Running on a laptop as a reader device

Useful for debugging with real data, or just reading the ledger on a bigger
screen.

```bash
git clone git@github.com:<you>/market-sentinel.git && cd market-sentinel
cp .env.example .env            # your token + the SAME passphrase
echo reader > data/device_role  # ← do this BEFORE anything else
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
bash scripts/sync.sh pull
python3 scripts/state.py status
```

**A reader refuses to change the ledger.** `portfolio.py delete ... --yes` and
`portfolio.py restore` print a message and do nothing unless `data/device_role`
says `writer`: the phone is the writer, and a change made on the laptop would
be overwritten on the next sync. Previews (`delete` without `--yes`), `list`
and `help` are read-only and work anywhere. A missing `device_role` counts as
`reader`.

You now have the phone's exact data. To reproduce a specific day:

```bash
git checkout <commit> -- state/
python3 scripts/state.py restore --force
```

> ⚠️ **Set `device_role` to `reader` first.** A laptop marked `writer` can
> push stale state over the phone's history. The role file is gitignored, so
> each device sets its own.

Both run scripts work on a laptop (`--force` to bypass the calendar), which
is the fastest way to test a change. Just do not let it push.

---

## Resource use

What a run costs is logged, not guessed. Every run script appends one line to
`out/usage.jsonl` (stage wall times, requests and rows downloaded, Claude
turns, tokens, cost, and the three output measures: candidates researched,
ideas published, holdings covered).

```bash
python3 scripts/usage.py show      # last 10 runs and averages
python3 scripts/usage.py turns us  # the --max-turns the next US run will use
bash scripts/ab_check.sh           # old commit vs working tree, same day
```

- **Network bytes** are recorded on Linux and Android from `/proc/net/dev`
  around each stage; on a laptop the field is empty, and requests and rows
  stand in for it. yfinance does not report bytes.
- **`--max-turns`** starts at `usage.max_turns` and tightens to the 90th
  percentile of your own logged runs plus 25% once `usage.auto_turns_min_runs`
  good runs exist. It never rises above the config ceiling, never tightens
  while a recent run hit the cap (`error_max_turns`), and never drops below 12.
- **`data/prices.db`** is a cache. If a ticker looks wrong, or after any
  doubt, `rm data/prices.db`; the next screen backfills a year (the slow
  first-run time). It is never synced or backed up. The same goes for
  `out/research_cache/` (notes older than 3 days are deleted by every run),
  `out/lifecycle_cache.json`, `out/pre_gate.json`, `out/analyst_brief.json`
  and `out/price_cache.json`.
- **Adjusted prices.** If the screener log shows `adjusted_refetch=N`, N
  tickers had a split or dividend since the last run and were refetched in
  full. A handful is normal around ex-dividend dates; hundreds means the
  cache was stale or Yahoo changed its adjustment, so delete it.
- **Pre-gate** removals are listed in `out/pre_gate.json` and in the funnel
  (`pre_gate`). To switch it off: `pre_gate.enabled: false`.
- **Lite runs** are decided by `brief.py lite`; the reasons it chose the full
  run are in the run log (`[brief] lite=False: ...`). Switch off with
  `lite_mode: false`. `out/lite_run.json` exists only on a quiet day.
- **A/B check.** `ab_check.sh` runs the previous commit's screener (in a
  temporary git worktree) and the working tree's, both with `--force`, then
  compares shortlist membership, metrics (tolerance 0.1%) and regimes. It
  downloads prices three times, so run it on Wi-Fi. The analyst's output is
  compared by hand for the same day, then tracked for a week through the three
  output measures in the weekly ⚙️ line.

---

## Routine maintenance

**Nothing weekly.** The Sunday job updates the Claude CLI, refreshes the
universes, prunes logs and rewrites the lessons file.

**Each January**, two things:

1. **Verify `data/nse_holidays.csv`** against the official NSE circular.
   Indian holidays follow no derivable rule, so this file genuinely needs
   maintaining. The self-test warns (advisory) if the list looks too short.
2. **Re-check the tax rates** in `config.yaml` after the Budget, particularly
   your slab rates and commodity-fund treatment, which has changed recently.

US holidays need nothing — they are computed from rules. See
[US market run](run-us.md#the-nyse-calendar-computes-itself).

**Offer documents** (`out/ipo_docs/`) clean up after themselves: each issue's
folder, PDF included, is deleted 7 days after its listing date. Extracting a
500-page RHP takes about 20-30 seconds on a laptop and longer on the phone; the
step runs before the analyst and its failure never stops the run.

**When a new Claude model family ships:** one line in `config.yaml`. The
existing value is an alias that already tracks the newest release within its
family.

**Occasionally:** `claude` CLI updates can break the Termux + proot install,
which is community-supported rather than official. Re-installing takes about
ten minutes.

---

## Outgrowing the phone

The phone is the ₹0/month option, not the reliable one. Two upgrade paths,
in increasing order of cost:

**A spare laptop or mini PC.** Same scripts, no proot, no MIUI fighting you.
Install per [Setup](setup.md) skipping Parts 1 and 6, use
`bash cron/setup_cron.sh` for the schedule, and mark it `writer` — then mark
the phone `reader` or retire it. This is the cheapest meaningful reliability
gain.

**GitHub Actions plus the Claude API** (~$5–15/month). Runs in the cloud, so
nothing depends on a device staying awake. Only the run scripts need editing;
everything else is unchanged. The trade-off is explicit: this bills metered
API usage instead of your Pro subscription, so it stops being free. Keep
`ANTHROPIC_API_KEY` out of the phone environment either way — the self-test
checks that project code never sets it.

Whichever you choose, the encrypted state in your private repo is what makes
the move safe: `sync.sh pull` on the new machine reproduces the full history,
and only one device should ever be `writer`.

---

[← Back to README](../README.md) · [Command and config reference →](reference.md)
