# v3.6 — US pre-open run, per-market regimes, and two real bugs

## The US market now gets its own run

```
07:15 IST  run_daily.sh  → India pre-open   (NSE opens 09:15)
17:30 IST  run_us.sh     → US pre-open      (NYSE opens 19:00, summer)
18:30 IST  run_us.sh     → US pre-open      (NYSE opens 20:00, winter)
```

Both US slots are installed; only one runs per day. India has no daylight
saving and the US does, so the open moves an hour twice a year. The gate in
`market_calendar.py` lets through only the slot that is really ~90 minutes
before the bell, so the schedule corrects itself on 1 Nov 2026 and
14 Mar 2027 with no edit.

The US run has its own prompt, report file and Telegram renderer, and is
stricter than the India pass: at most 2 ideas, a 5% minimum gross target
(FX makes the 3% India floor meaningless), long-only, and it states the tax
facts that differ — 730 days to long-term, no Sec 112A allowance, mandatory
Schedule FA disclosure.

New commands:

```bash
python3 scripts/market_calendar.py us        # next 10 US sessions in IST
python3 scripts/market_calendar.py us_gate   # would this moment run?
bash scripts/run_us.sh --force               # run now, ignore the gate
```

## Fixed: one regime gate was blocking a whole market

`regime_mechanical` was computed from NIFTY alone, and the prompt's regime
gate blocked all new swing longs when it read BEARISH. So a falling Indian
index was silently suppressing every US candidate — the exact opposite of
what an LRS account is for.

`market_context.json` now carries `regimes` with a separate state for
`india` (NIFTY) and `us` (S&P 500), and both prompts gate each idea on its
own market. `regime_mechanical` is retained so older context files still
work.

## Fixed: the lifecycle layer was reading keys that do not exist

v3.5's dossier builder looked for shortlist sections named `local` and
`global`. The screener writes `india` and `us`. So the past/present/future
layer covered **nothing from the shortlist** — only existing holdings — which
is why the analyst kept reporting "no lifecycle data" and "lifecycle.json
lacks coverage" for exactly the candidates it was built to research.

Worse, the test I wrote asserted my own invented key names, so it passed
while the code it guarded was broken. The ticker scan is now
structure-agnostic, and there is a test pinning the real contract: if the
screener ever renames a section, it fails there instead of in a month of thin
research.

## Fixed: a 9-month US hold was taxed as long-term

`tax_pct` applied the 13% Indian LTCG rate to any "invest" idea. But a
foreign share needs **730 days**, not 365 — so a 9-month US idea should be
taxed at the slab (~31.2%). The error was about eighteen points of the gain,
which is the difference between a publishable edge and a loss. Gold and
silver ETFs had the same problem at 12 months.

Tax now follows the stated horizon against the correct threshold per asset
class, and a test pins `costs.py` and `plan.py` to the same numbers so they
cannot drift apart.

## Also

- The US report shows the open time and minutes to the bell, flags early
  closes (13:00 ET), and carries a `data/us_early_close.csv` list.
- `costs.py`, `plan.py` and `tracker.py` take `--report <file>` so the US run
  reuses the same arithmetic on its own report instead of duplicating code.
- 61 self-tests, up from 46. The new ones cover the DST arithmetic against
  the tz database for two years, the "exactly one slot fires per day"
  invariant, US holidays and weekends, the per-market regime contract, and
  the holding-period tax table.
