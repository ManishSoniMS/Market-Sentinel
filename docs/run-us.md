[← Back to README](../README.md)

# US market run

The evening job, ~90 minutes before the NYSE bell. US orders execute on
**INDmoney** (LRS account, fractional shares, so any rupee amount works).

```bash
bash scripts/run_us.sh            # the scheduled behaviour (gate decides)
bash scripts/run_us.sh --force    # run now, ignoring the clock and calendar
```

---

## When it runs

| US season                    | NYSE open (IST) | NYSE close (IST) | Slot that runs |
|------------------------------|-----------------|------------------|----------------|
| **EDT** — mid-Mar to end Oct | 19:00           | 01:30 next day   | **17:30 IST**  |
| **EST** — Nov to mid-Mar     | 20:00           | 02:30 next day   | **18:30 IST**  |

Next changeovers: **1 Nov 2026** and **14 Mar 2027**. You do not have to do
anything on those dates.

Check what your machine thinks at any time:

```bash
python3 scripts/market_calendar.py us        # next 10 sessions, in IST
python3 scripts/market_calendar.py us_gate   # would this exact moment run?
```

```
DATE        DAY  OPEN IST  CLOSE IST       START RUN  STATUS
2026-10-14  Wed  19:00     01:30 next day  17:30      open
2026-11-02  Mon  20:00     02:30 next day  18:30      open
2026-11-26  Thu  20:00     02:30 next day  18:30      HOLIDAY
2026-11-27  Fri  20:00     02:30 next day  18:30      early close
```

---

## Why the US needs its own run

The India job fires at 07:15 IST. At that moment the last US close was
01:30–02:30 IST **that same morning** — and on a Monday, the previous
**Friday**, nearly three days earlier.

So a US entry zone set at 07:15 IST would be acted on eleven hours later,
into a tape that has since absorbed a full session of news, any overnight
earnings, and the pre-market. The prices the system quoted would be stale and
the levels meaningless.

The evening run uses the most recent US close plus tonight's pre-market, with
the bell 90 minutes away. It also re-screens with `--force`, because the
morning shortlist's US rows are exactly the stale data this run exists to
avoid.

## Why two cron slots

India has no daylight saving. The US has. So the US open *moves* in IST —
19:00 in summer, 20:00 in winter — and a single fixed cron line would be an
hour wrong for roughly five months a year.

Rather than ask you to edit cron twice a year (and silently break if you
forget), both slots are installed and the run gates itself:

```
17:30 IST slot fires → am I ~90 min before the real open today?
                       summer: yes → run.   winter: no → exit 0, silently.
18:30 IST slot fires → winter: yes → run.   summer: no → exit 0, silently.
```

Exactly one slot runs per trading day, in either season. There is a test that
asserts this across four dates spanning both changeovers, and another that
checks the built-in daylight-saving rule against the timezone database for
two full years.

## The NYSE calendar computes itself

Every NYSE closure follows a rule, so the calendar is **derived in code**
rather than read from a list that can go missing or go stale:

- **Weekend-shifted fixed dates** — New Year's Day, Juneteenth, Independence
  Day, Christmas. A Saturday holiday moves to the Friday, a Sunday one to the
  Monday, and a Saturday New Year is not observed at all.
- **Nth-weekday rules** — MLK Day, Washington's Birthday, Memorial Day, Labor
  Day, Thanksgiving.
- **Good Friday**, from the Gregorian Easter algorithm.
- **13:00 ET half-days** — the day after Thanksgiving, plus Independence Day
  eve and Christmas Eve when each is a weekday and not itself the holiday.

The computed 2026 calendar was cross-checked against the hand-made list that
originally shipped: all ten dates match exactly.

`data/us_holidays.csv` and `data/us_early_close.csv` are now **optional
additions**, for the unscheduled closures no rule can predict — a national
day of mourning, a weather closure. Delete both and the calendar is still
correct; a test deletes them and verifies exactly that.

> This replaced a real failure: a missing `us_early_close.csv` once blocked a
> report entirely. A missing data file must never stop a run, and there is now
> a test that enforces that rule across the whole suite.

---

## Test run, step by step

```bash
cd ~/market-sentinel
bash scripts/run_us.sh --force
```

### What you should see

**0. The self-update** — identical to the India run: verified code is pulled
on the `writer` before anything else, including the slot gate (so both cron
slots update; the second finds nothing new).

**1. The slot gate**

```
[calendar] US gate: RUN — 90 min before the US open (19:00 IST)
```

Without `--force`, a wrong-slot or closed-market result exits cleanly:

```
[calendar] US gate: SKIP — wrong slot: ideal start 17:30 IST for a 19:00
           open, now 18:30 (60 min off) — the other cron slot handles today
[calendar] US gate: SKIP — US market closed today (US holiday)
```

Both are success. Nothing is sent.

**2. Self-test, then the Claude preflight** — identical to the India run.

**3. Holdings, risk, routes, compliance, call evaluation.**

**4. A forced re-screen**

```
[screen:US] scanned=460 shortlisted=20
[context] regimes: india=BEARISH | us=NEUTRAL | crypto=UNKNOWN
```

**5. Lifecycle dossiers**, then **Claude** against
`scripts/analyst_prompt_us.md`, writing `out/report_us.json`.

**6. Gates and deployment maths**, with `--report report_us.json` so the
India report is never touched:

```
[costs] enriched 1 ideas; cost-filtered: ['TWLO (net R:R 1.01 < 1.2)']
```

**7. Delivery**

```
[telegram] US pre-open sent ✅
```

The message is headed 🗽 **US PRE-OPEN** with the open time and minutes to
the bell, so it is never confused with the morning briefing.

---

## How the US pass differs from the India pass

It is deliberately stricter, because the costs are higher.

|                          | India                  | US                           |
|--------------------------|------------------------|------------------------------|
| Max ideas                | 3                      | **2**                        |
| Minimum net gross target | 3%                     | **~5%**                      |
| Direction                | long + intraday shorts | **long only**                |
| Round-trip cost floor    | ~0.5–1.3%              | **~2% on FX alone**          |
| Long-term after          | 365 days               | **730 days**                 |
| ₹1.25 lakh allowance     | yes                    | **no** (Sec 112, not 112A)   |
| Annual ITR disclosure    | normal                 | **Schedule FA mandatory**    |
| Lot size                 | whole shares           | fractional, any rupee amount |

**Long only** because INDmoney US is a cash account: no shorts, no options,
no leveraged or inverse ETFs (SQQQ, TQQQ and similar are blocked by name).

**The FX floor is the dominant constraint.** About 1% each way means a round
trip starts ~2% behind before brokerage. So the prompt demands a wider edge
on anything under three months and pushes toward the invest horizon where
that 2% is amortised over years.

**Earnings matter more.** US large caps routinely move 8–15% overnight on a
print, so no new entry is allowed within three days of earnings unless the
thesis *is* the earnings event — and the card must state whether the print is
before or after the bell.

**It screens US only.** The evening run passes `--markets us` to the
screener, so it downloads only US prices (new days only, from
`data/prices.db`); India's shortlist and regime are carried over from the
morning and labelled with their date. After the value screen it collects
the news (`news.py us`, the same world stories, tagged with US sectors), then
computes chart levels (`chart.py run`, the brief's CHART lines; no NSE data
in the US run), runs `pregate.py us`, builds
the brief (`brief.py lite us`) and sizes `--max-turns` from logged runs. A
quiet US evening can be a *lite run*; the message says so. See
[Operations](operations.md#resource-use).

**Fresh results are measured, not guessed.** Before the dossiers are built,
`earnings.py scan` reads the Nasdaq earnings calendar for the last sessions
(it records whether each release came before or after the bell), measures the
price reaction against the S&P 500, and writes `out/earnings.json`; the US
report then carries a 📊 RESULTS JUST OUT block after your US holdings. The
`post_earnings` setup works the same way as in India: no entry on the reaction
day, a pullback entry in sessions 2-10, stop below the reaction-day low, and
the S&P 500 regime (not India's) decides whether it is allowed at half size.
See [Reports](reports.md#results-just-out).

**Last, before the backup,** `archive_reports.py` copies the day's report files
into `out/archive/<date>/` for the [local GUI](gui.md#past-reports). It never
fails a run.

---

## Regimes are per market

This fixed a real bug worth understanding.

`regime_mechanical` used to be computed from NIFTY alone, and the regime gate
blocked all new swing longs when it read BEARISH. So a falling Indian index
was silently suppressing **every US idea** — the exact opposite of what an
LRS account is for. You diversify abroad *because* the home market is weak.

Now `out/market_context.json` carries:

```json
"regimes": {
  "india":  {"state": "BEARISH", "detail": "NIFTY below falling 50DMA",  "pct_from_50dma": -3.8},
  "us":     {"state": "NEUTRAL", "detail": "S&P 500/50DMA mixed",        "pct_from_50dma":  0.9},
  "crypto": {"state": "UNKNOWN", "detail": "judged on BTC in context"}
}
```

Each idea is gated on its own market's regime. Cross-market blocking is
explicitly forbidden in both prompts, and the US report states the India
regime only to note that it does **not** apply:

> 🇮🇳 *India BEARISH — does not gate these US ideas.*

---

## Expect it to publish rarely

With FX and the 730-day rule both priced correctly, the US bar is genuinely
high. A worked example from testing: Microsoft, 9.4% gross target, 6.6% stop
— **rejected**, net reward-to-risk 1.01 against a 1.2 minimum.

That is the gate working, not failing. The cost really is that high, and a
marginal US swing trade loses money by arithmetic. Expect most US ideas to
appear in the invest section, where FX amortises over years.

If you would rather see borderline US ideas flagged than dropped, that is a
config change — the portfolio governor already works that way, and the same
advisory treatment can be applied to the net-edge gate for US ideas.

---

## Verify your broker costs

Two numbers drive the entire US cost floor and only you can confirm them,
from inside INDmoney:

```yaml
# config.yaml
intl:
  broker:
    brokerage_pct: 0.25      # sources disagree — some report $0
    fx_markup_pct: 1.0       # ~0.8–1.5% reported; the dominant cost
    wire_fee_inr: 0
```

If brokerage is really $0, every US idea gets meaningfully more attractive.
If the FX markup is 1.5% rather than 1%, the floor rises to ~3% round trip.
Worth ten minutes in the app.

---

## Troubleshooting

| Symptom                                   | Cause and fix                                                                                                                             |
|-------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| Exits immediately, no message             | Normal. The gate said wrong slot, weekend, or US holiday. `python3 scripts/market_calendar.py us_gate` prints the reason.                 |
| `tzdata present: false`                   | The timezone database is missing. The built-in DST rule is used, tested and correct — but install it: `apt install -y tzdata`.            |
| Ran at the wrong hour                     | Check both cron slots are installed. `crontab -l                                                                                          | grep run_us` should show two lines, 17:30 and 18:30. |
| No US ideas, ever                         | Likely correct — see above. Check the `WHY NO US IDEAS TONIGHT` block for the named reason per candidate.                                 |
| Block says results feeds were unreachable | `earnings.py scan` found no source. Run `python3 scripts/earnings.py scan` and read its error lines; the run continues without the block. |
| US ideas rejected for "no lifecycle data" | `lifecycle.py build` failed or was skipped. Run `python3 scripts/lifecycle.py show` to see coverage.                                      |
| Report overwrote the India one            | Should be impossible: separate report files and a test asserting the India run never touches `report_us.json`. File a bug.                |

---

[← Back to README](../README.md) · [Reading the reports →](reports.md)
