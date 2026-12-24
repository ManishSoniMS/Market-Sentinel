[← Back to README](../README.md)

# Indian market run

The 07:15 IST job. NSE opens at 09:15, so the briefing lands roughly 75
minutes before the bell.

```bash
bash scripts/run_daily.sh            # the scheduled behaviour
bash scripts/run_daily.sh --force    # ignore the market calendar (testing)
```

---

## Test run, step by step

Run it with `--force` the first time so a weekend or holiday does not stop
it. Expect 10–20 minutes on phone hardware, 3–5 on a laptop.

```bash
cd ~/market-sentinel
bash scripts/run_daily.sh --force
```

### What you should see, in order

**0. The self-update**

```
[self-update] 🔄 Updated to 1a2b3c4 "Fix the fee cap"
[self-update] code up to date at 1a2b3c4
[self-update] update skipped: device role is 'reader' (code is written here, not pulled)
```

The first step of every run, before the calendar and the self-test. On the
`writer` phone it pulls verified code from GitHub or keeps the last good
code; anywhere else it says why it skipped. When the code changed, the run
restarts itself on the new code. See
[Operations → Self-update](operations.md#self-update).

**1. The calendar check**

```
[calendar] {'date': '2026-10-14', 'nse_open_today': True, ...}
```

Without `--force`, a weekend or NSE holiday exits cleanly here with
`NSE closed today — skipping run.` That is success, not failure.

**2. The self-test (a few seconds)**

```
N/N passed
```

If a **critical** test fails the run stops and nothing is published — the
arithmetic is wrong, so a report would be worse than no report. If an
**advisory** test warns, the run continues and the warning is carried into
your Telegram message under 🔧 SYSTEM HEALTH.

**3. The Claude preflight**

A one-token call that proves the CLI is installed and logged in. If this
fails you are almost certainly not logged in on this machine: run `claude`
and choose "Log in with Claude account".

**4. Portfolio intake and context**

```
[portfolio] polled 0 new messages
[risk] analysed 5 positions
[intl] 4 routes compared
[calendar] IPO feed: 2 live
```

**5. Tracker evaluation** — yesterday's open calls judged against real
prices, before any new ideas are generated:

```
[tracker] evaluate: 8 open, 1 target hit, 0 stopped, 2 time-exited
[tracker] exported 8 open calls
```

**6. The screen (the slow part)**

```
[context] indices=6 world=7 crypto=6 flows=no (not fetched: www.nseindia.com: NSE terms of use ...)
[context] regimes: india=BEARISH | us=NEUTRAL | crypto=UNKNOWN
[screen:IN] scanned=444 shortlisted=30
```

The per-market regimes are listed separately on purpose: India is judged on
NIFTY, the US on the S&P 500. `world=7` is the yields, dollar, oil, gold,
VIX and USD/INR levels; `flows=no` with a reason is expected while no flows
source is allowed (see [How it works](how-it-works.md#world-news-flows-and-official-data)).

**6b. Official data** — `official.py run` reports each exchange source as
`ok`, `not allowed` (with the reason from config), `stopped` (403/429) or
`failed`. As shipped they are all `not allowed`.

**7b. The news** (after the value screen, so candidates are tagged too):

```
[news] "Federal Reserve when:1d" - Google News: 100 entries -> 20 used
[news] 537 entries from 30 feeds (1 failed) -> 443 stories, top 25 written
[news] gdelt: oil supply risk: 412 articles, tone -3.1; ...
[news] events in the next 7 days: 1
```

**`0 entries` means the news layer is blind** — the report will say so and
drop conviction a notch, but it is worth investigating. A `FAILED` feed is
logged with its error; one failing is normal, many means the network.

Yahoo will complain about a few delisted tickers (`BAGMANE.NS`,
`DUMMYHEG.NS`). Harmless noise from a stale universe file; see
[Operations](operations.md#noisy-but-harmless).

**7. The lifecycle dossiers**

```
[lifecycle] 42 assets (18 fresh, 24 cached), 2 failed
```

Cached for about 20 hours, since fundamentals move on quarters.

**8. Claude's research** — several minutes, silent. Then:

```
[claude] trying model: ...
[claude] success with model: ...
```

**9. The gates**

```
[costs] enriched 2 ideas; cost-filtered: ['TATASTEEL.NS (geometry: target 11.2% > reachable 7.9%)']
[plan] deployment math added to 2 idea(s); wallet INR 25,790.05
[tracker] logged 2 calls
```

Ideas dying here is the system working. The report explains each drop.

**10. Delivery**

```
[telegram] daily sent ✅
```

Anything else — including silence — means the message did not arrive. See
[Operations → Telegram](operations.md#the-run-says-done-but-no-message-arrived).

---

## What the India run actually does

Everything in the pipeline except the US-specific prompt. Specifically:

| Stage               | Script                                                       | Output                                                                                                                                                                                        |
|---------------------|--------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Self-update         | `self_update.sh` (via `lib_update.sh`)                       | pulls verified code or keeps the last good; `out/self_update.json`                                                                                                                            |
| Self-test           | `tests/run_tests.py`                                         | blocks on critical failure                                                                                                                                                                    |
| Calendar gate       | `market_calendar.py gate`                                    | exits 3 if NSE is closed                                                                                                                                                                      |
| Command intake      | `portfolio.py poll`                                          | reads your `/buy`, `/sell`, `/wallet` messages                                                                                                                                                |
| Holdings export     | `portfolio.py export`                                        | `out/portfolio.json`                                                                                                                                                                          |
| Risk X-ray          | `risk.py analyse`                                            | `out/risk.json`                                                                                                                                                                               |
| FA snapshot         | `compliance.py snapshot`                                     | daily peak-value record                                                                                                                                                                       |
| IPO calendar        | `ipo.py calendar`                                            | `out/ipo_raw.json`                                                                                                                                                                            |
| IPO offer documents | `ipo.py docs`                                                | `out/ipo_docs/<slug>/` (RHP, pages, sections)                                                                                                                                                 |
| Route costs         | `intl.py analyse`                                            | `out/intl.json`                                                                                                                                                                               |
| Call evaluation     | `tracker.py evaluate`                                        | grades yesterday's calls                                                                                                                                                                      |
| Quant screen        | `screener.py --markets india`                                | `out/shortlist.json`, `out/market_context.json` with world levels and FII/DII flows; prices from `data/prices.db` (US is screened by the evening run)                                         |
| Official data       | `official.py run`                                            | `out/official.json`; only domains on `scrape.allowed_domains` are fetched. Includes the NSE MCP stage (closes, corporate actions, breadth and valuation into `out/market_context.json` `nse`) |
| Fresh results       | `earnings.py scan`                                           | `out/earnings.json`                                                                                                                                                                           |
| Fundamentals        | `lifecycle.py build`                                         | `out/lifecycle.json`                                                                                                                                                                          |
| Value screen        | `value.py`                                                   | `out/value.json`                                                                                                                                                                              |
| News                | `news.py india`                                              | `out/news.json` (stories, channels, holdings, GDELT, events ahead); headlines into `out/market_context.json`                                                                                  |
| Chart analysis      | `chart.py run`                                               | `out/charts.json` (the brief's CHART lines)                                                                                                                                                   |
| Pre-gate            | `pregate.py india`                                           | `out/pre_gate.json`: candidates no setup could pass                                                                                                                                           |
| Brief + lite check  | `brief.py lite india`                                        | `out/analyst_brief.json`; on a quiet day `out/lite_run.json` and a 12-turn holdings-only run                                                                                                  |
| Results block       | `earnings.py enrich`                                         | the 📊 block and stances in `out/report.json`                                                                                                                                                 |
| Research            | `claude -p --output-format json` + `analyst_prompt_daily.md` | `out/report.json`; the JSON result goes to `out/claude_last.json` for the usage log                                                                                                           |
| Gates + net figures | `costs.py enrich`                                            | drops unsound ideas                                                                                                                                                                           |
| IPO late documents  | `ipo.py docs --late`                                         | `ipo_docs_late`: after the analyst, before enrich; at most 3 fetches / 4 minutes; never fails the run |
| Deployment maths    | `plan.py enrich`                                             | the 💸 block                                                                                                                                                                                  |
| Record              | `tracker.py log`                                             | so it can be graded later                                                                                                                                                                     |
| Send                | `send_telegram.py daily`                                     | your phone                                                                                                                                                                                    |
| Chart images        | `chart.py` (`send_images`)                                   | up to three PNGs after the report; skipped without matplotlib                                                                                                                                 |
| GUI snapshot        | `archive_reports.py`                                         | today's report files into `out/archive/<date>/` (before the backup step); never fails the run |
| Backup              | `sync.sh push`                                               | only if everything above succeeded                                                                                                                                                            |

---

## What the India run may recommend

- **Indian equities**, NSE/BSE listed only, executed on Groww.
- **Gold and silver exposure** via NSE-listed ETFs (GOLDBEES, SILVERBEES,
  TATAGOLD and similar). These are *not* equity-oriented, so they need 730
  days for long-term and get no ₹1.25 lakh allowance.
- **One crypto major** at most (BTC/ETH/SOL class), flagged `off_groww`
  because you execute it on a separate exchange.
- **Intraday shorts**, at most two, and only in a confirmed bearish Indian
  regime. Retail cash-market shorts in India must be squared off the same
  day, so these always carry the 15:20 IST deadline and `risk_tier: HIGH`.
- **IPO analysis** whenever a mainboard issue is open or opens within three
  days. It is judged from the company's own offer document: `ipo.py docs`
  takes the issues from SEBI's RHP filings and downloads them before the
  analyst starts, the analyst quotes facts with
  page numbers, and `ipo.py enrich` checks every quote afterwards. Two cards
  per issue follow the main report ([IPO cards](reports.md#ipo-cards)). A
  missing document never stops the run; the verdict is capped at `NEUTRAL`.
  After the analyst, the `ipo_docs_late` stage (`ipo.py docs --late`) tries
  again for any issue it named that has no document, using the SEBI link the
  analyst found. The verdict stays capped that day; the next run reads it.

Hard exclusions, enforced in the prompt: no F&O, no leverage, no penny stocks
(under ₹50), no MCX instruments, no multi-day equity shorts.

Commodities in the context file — crude, gas, copper, gold, silver — are
treated as **macro drivers** to justify equity ideas (crude down → OMC and
aviation margin tailwind), never as directly tradeable instruments.

---

## Daily operation

Once scheduled there is nothing to do. The message arrives around 08:00 IST.

Three things worth doing when it lands:

1. **Read the funnel on no-trade days.** It is the most informative part of a
   quiet report: 50 screened → 5 considered → 0 published, with a named reason
   for each rejection. That distinguishes a quiet market from an
   over-restrictive ruleset.
2. **Register anything you actually execute**, same day, over Telegram:
   `/buy RELIANCE 12 1418 invest`. Without this the scorecard grades its own
   calls while your real P&L diverges silently.
3. **Act on exit alerts first.** Pruning is cheaper than adding.

Full reading guide: **[Reading the reports](reports.md)**.

---

## Weekend and holiday behaviour

Without `--force`, the run checks the NSE calendar and exits cleanly on
weekends and holidays. No message is sent, which is correct — a trade
recommendation on a closed market is noise.

Holiday list: `calendar/nse_holidays.csv` (tracked, so a fresh clone has it),
one `YYYY-MM-DD` per line; `data/nse_holidays.csv`, if present, adds
device-local dates. **Verify it each January** against the official NSE circular — Indian holidays follow no
derivable rule, so this file genuinely has to be maintained. The self-test
warns (advisory) if the list looks too short.

(US holidays are different: those *are* rule-based, so they are computed in
code. See [US market run](run-us.md#the-nyse-calendar-computes-itself).)

---

## The weekly review

```bash
bash scripts/run_weekly.sh
```

Safe on **any** day at **any** time — it always covers the trailing seven
days. And if a Sunday is ever missed (phone off, you forgot), the next daily
run detects it via `data/.last_weekly` and runs the weekly automatically.

The Sunday job also builds dossiers for the **whole India universe**
(`lifecycle.py universe`, about 440 names, a 7-day cache, resumable if the
phone stops partway), runs the value screen, collects the news with the
global events for the next ten days (`news.py weekly`), and runs
`lessons.py check`. Daily runs
reuse those dossiers and refresh only holdings, the shortlist and companies
that just reported, so the morning run stays light.

The Sunday job adds: the scorecard against NIFTY 50 / S&P 500 / BTC, a
post-mortem that rewrites `data/lessons.md`, the week-ahead calendar, the
attribution analysis, and one rotating **deep dive** on a single holding.

---

## Troubleshooting this run

| Symptom                                | Cause and fix                                                                                                                                     |
|----------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| Stops at the self-test                 | A critical test failed. Run `python3 tests/run_tests.py` and read it. The arithmetic is wrong; do not trust any report until green.               |
| `claude CLI cannot run at all`         | Not logged in on this machine. Run `claude`, choose "Log in with Claude account".                                                                 |
| `[news] 0 entries`                     | Feeds blocked or offline. Report will say `news_blind`. Check connectivity; feeds are listed in `config.yaml` (`news_feeds`, `news_feeds_world`). |
| `STOPPED for today: HTTP 429`          | A data site (GDELT, say) rate-limited us. The fetch policy leaves it alone until tomorrow by design; nothing to fix unless it repeats daily.      |
| `claude analysis failed on all models` | Usage limit, or the model wrote invalid JSON. Check `out/run_<date>.log` for the raw output.                                                      |
| Run says done, no message              | `python3 scripts/send_telegram.py test`, then `resend`. See [Operations](operations.md#the-run-says-done-but-no-message-arrived).                 |
| Works on Mac, fails on phone           | Almost always raw Termux instead of Ubuntu. `proot-distro login ubuntu` first.                                                                    |

Everything else: **[Operations and troubleshooting](operations.md)**.

---

[← Back to README](../README.md) · [US market run →](run-us.md)
