# v3.7 — documentation restructure

No code changes. The 671-line README became a 142-line landing page plus
nine linked guides in `docs/`.

## Why

The README had grown to cover setup, two different test runs, the Telegram
commands, the tax engine, international routes, IPO analysis, the risk
module, state sync and troubleshooting — in one scroll, with no way to find
the part you needed.

## The new structure

| File                        | Lines | Purpose                                            |
|-----------------------------|-------|----------------------------------------------------|
| `README.md`                 | 142   | What it is, the schedule, a doc map, honest status |
| `docs/how-it-works.md`      | 429   | **Plain English first, then technical**            |
| `docs/setup.md`             | 350   | Phone → Linux → Claude → Telegram → scheduled      |
| `docs/run-india.md`         | 240   | The 07:15 India run, step by step                  |
| `docs/run-us.md`            | 269   | The US evening run, DST, the slot gate             |
| `docs/reports.md`           | 384   | Every block on your phone, explained               |
| `docs/portfolio-and-tax.md` | 325   | Ledger, wallet, fee and tax engine                 |
| `docs/international.md`     | 209   | Routes, premium trap, LRS, Schedule FA             |
| `docs/operations.md`        | 300   | Doctor, troubleshooting, state sync, upgrades      |
| `docs/reference.md`         | 387   | Every command, file, config key, glossary          |

`docs/how-it-works.md` is new, and is the one to hand to someone who asks
what the project does. Part 1 explains the whole system with no code — the
six-step problem, the judgement/arithmetic split, the seven pipeline stations,
why it runs twice a day, why it often recommends nothing, how it grades
itself. Part 2 is the architecture diagram, the division-of-labour table, all
eighteen scripts, every gate with its real threshold, the tax table, the
measurement-honesty mechanisms, the failure design, and a list of approaches
tried and rejected with reasons.

## Verified

- **All internal links and anchors resolve** — 18 markdown files checked with
  GitHub's slug rules.
- **All 55 documented commands exist and dispatch**, checked against each
  script's actual argument handling. Ten were additionally smoke-tested.
- **No topic lost** — 58 distinctive phrases from the old README traced into
  the new set. Two things had been over-compressed and were restored: the
  full risk-module output list, and the upgrade path off the phone.
- 63/63 self-tests still green.
