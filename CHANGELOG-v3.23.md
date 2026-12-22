# v3.23 — forbidden instruments are dropped from published ideas

**Epoch: `ruleset_version` v2.9.** Which ideas get published changed.

## Fixed
The invariant check (F&O, MCX, leveraged or inverse products, penny stocks,
multi-day equity shorts) ran only on near-misses. A published idea relied on
the analyst prompt alone: in a test with made-up ideas, a Rs 30 stock and
TQQQ both came out published. `costs.py enrich` now drops them from every
section, value included, before any other gate, under the new funnel gate
`invariant`.

The fraud keyword match stays on near-misses only. It reads free text, where
"no fraud concerns" also matches.

## Tests
`published_ideas_never_include_forbidden_instruments`.

## Checked
- None of the calls in this machine's `data/calls.db` breaks the instrument
  rules.

## Not verified
- No `run_daily.sh --force` / `run_us.sh --force` run: they send Telegram
  messages and write to the call ledger.
- Leveraged products are recognised by a ticker list and name patterns, so a
  product matching neither still gets through.
