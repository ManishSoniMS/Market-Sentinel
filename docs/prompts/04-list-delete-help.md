# Task 04 — List, delete and help for every registered entry

Prerequisite: read `docs/prompts/00-context.md` first and obey every
invariant in it.

If task 03 (IPO budget, `/ipo` commands) has been done, cover IPO
applications below. If it has not, skip the IPO parts and say so in your
summary.

---

## Why

The owner registers three kinds of entries over Telegram:

| Kind             | Command                                                        | Where it lives                     |
|------------------|----------------------------------------------------------------|------------------------------------|
| Trades           | `/buy`, `/sell`, `/ipo allotted`                               | `txns` in `data/portfolio.db`      |
| Cash             | `/deposit`, `/withdraw`, plus automatic mirrors of every trade | `cash_txns` in `data/portfolio.db` |
| IPO applications | `/ipo applied`                                                 | `data/ipo_applications.json`       |

Today only trades can be listed and deleted (`/list`, `/delete ID`, `/undo`).
A mistaken deposit or IPO application cannot be removed at all. And `/help`
is a hand-written string in `portfolio.py` that has already drifted from the
real command set.

There is also a real bug to fix on the way: **deleting a trade leaves its
cash mirror behind.** `/buy` writes a row to `txns` and a matching row to
`cash_txns`, but nothing links the two. `/delete 7` removes the trade and
leaves the wallet debited for a purchase that no longer exists. Confirm
this in the code before fixing it.

## 1. One ID scheme across all three ledgers

Give every entry a prefixed ID so a single command can address any of them:

- `T12` — trade (row 12 in `txns`)
- `C5` — cash entry (row 5 in `cash_txns`)
- `I3` — IPO application (entry 3 in `ipo_applications.json`; add a stable
  integer `id` field if entries do not have one)

A bare number (`/delete 12`) keeps meaning `T12`, so existing habits still
work.

## 2. Soft delete, not hard delete

These are financial records. A deletion must be recoverable and visible in
history, and state sync must not lose it.

- Add a nullable `voided_at TEXT` column to `txns` and `cash_txns` through
  the existing `MIGRATIONS` list in `portfolio.py` (additive, never alters
  stored rows).
- For IPO applications, add `"voided_at"` to the JSON entry.
- Deleting sets `voided_at` to the current timestamp. Nothing is removed
  from disk.
- **Every reader must exclude voided rows**: FIFO lots and positions in
  `portfolio.py`, `open_lots()`, `realised_this_fy()` and `cash_balance()` in
  `plan.py`, the IPO budget check, `compliance.py` if it reads trades, and the
  `export` to `out/portfolio.json`. Grep for every `FROM txns` and
  `FROM cash_txns` and fix each one. Missing one means a deleted trade still
  counts towards tax.

## 3. Link trades to their cash mirror

- Add a nullable `txn_id INTEGER` column to `cash_txns`.
- When `/buy`, `/sell` or `/ipo allotted` writes its cash mirror, store the
  trade's ID there.
- Deleting a trade voids its linked cash row in the same database
  transaction. Restoring the trade restores the cash row.
- **Old rows have no link.** For a trade with no linked cash row, do not
  guess by matching amounts. Void the trade only, and tell the owner:
  `Cash entry for this trade was recorded before linking existed. Check
  /list cash and delete it separately if needed.`

## 4. Safety rules for deletion

- **Two steps.** `/delete T12` shows the full entry and replies with the
  exact confirm command: `/delete T12 confirm`. Only the confirm form
  changes anything. A confirm for an ID that was not shown in the last
  10 minutes is still accepted; the preview step exists so the owner sees
  what he is removing, not as a lock.
- **Refuse to break FIFO.** Deleting a BUY whose shares have since been
  partly or fully sold would leave a sale with nothing to match. Refuse and
  name the SELL rows that depend on it, e.g.
  `T12 bought 10 TCS.NS; T15 sold 6 of them. Delete T15 first.`
- **Cash cannot go silently negative.** If voiding a deposit makes the
  wallet negative, allow it (the owner may be correcting a real mistake)
  but say the new balance in the reply.
- **Already voided** → say so, and point to `/restore`.
- `/undo` keeps working: it voids the most recent non-voided trade **and**
  its linked cash row, with the same FIFO check. It does not need the
  confirm step, because it shows what it removed and `/restore` reverses it.

## 5. Commands

Telegram:

```
/list                  last 10 entries across all ledgers, newest first
/list 25               last 25
/list trades           trades only        (alias: /list t)
/list cash             cash entries only  (alias: /list c)
/list ipo              IPO applications   (alias: /list i)
/list voided           voided entries, so mistakes can be reviewed
/delete T12            preview what will be removed
/delete T12 confirm    void it (and its linked cash row)
/restore T12           un-void it
/undo                  void the last trade and its cash mirror
/help                  every Telegram command, grouped
/help <command>        detail and examples for one command, e.g. /help delete
/help cli              terminal commands
```

Each `/list` line must show: prefixed ID, date, type, ticker or note,
quantity and price (trades), rupee amount, and for trades the linked cash ID
if there is one. Keep lines short enough for a phone.

Terminal, in `scripts/portfolio.py`, sharing the same functions as the
Telegram handlers (no second implementation):

```bash
python3 scripts/portfolio.py list [n|trades|cash|ipo|voided]
python3 scripts/portfolio.py delete T12 [--yes]
python3 scripts/portfolio.py restore T12
python3 scripts/portfolio.py help
```

`delete` without `--yes` prints the preview and exits. Any command that
changes data must **refuse on a `reader` device** (`data/device_role`), with
a message explaining that the phone is the writer and the change would be
overwritten on the next sync.

## 6. Help that cannot go stale

Replace the hand-written `HELP` string with one command registry in
`portfolio.py`: a list of entries with `command`, `args`, `summary`,
`detail`, `example` and `group` (`Trades`, `Cash & wallet`, `IPO`,
`Prices`, `Corrections`, `Help`). Render from it:

- `/help` — grouped list of commands with one-line summaries. Must fit in
  one Telegram message; send through the existing line-boundary chunker if
  it does not.
- `/help <command>` — the detail and example for that command. Unknown
  name → list the closest matches.
- `/help cli` — the terminal commands, from a second registry list of the
  scripts in `docs/reference.md` that the owner uses most: run scripts,
  `tests/run_tests.py`, `doctor.sh`, `market_calendar.py us`, `plan.py`
  buy/sell/taxbook, `portfolio.py` list/delete/restore/check, `lifecycle.py
  show`, `send_telegram.py test|resend`. Mark which ones change data.
- `python3 scripts/portfolio.py help` prints both.

**Telegram command menu.** Add
`python3 scripts/portfolio.py set-menu`, which calls the Bot API
`setMyCommands` with every registry entry (command name without the slash,
lowercase, plus the summary) so the commands appear when the owner types
`/` in Telegram. Print the API response. Do not call it automatically on
every run; it only needs re-running when commands change. Mention it in the
CHANGELOG.

## Tests (critical tier, code and config only)

Fixtures in a temp directory only; never the real `data/`.

1. `delete_trade_voids_its_cash_mirror` — `/buy` then `/delete T1 confirm`:
   wallet returns to its pre-buy balance. **Regression test for the orphaned
   cash row; name it so that is obvious.**
2. `deleted_trade_is_excluded_everywhere` — after voiding a BUY: no
   position, no FIFO lot, no realised gain, not in `out/portfolio.json`.
3. `delete_refuses_to_break_fifo` — BUY T1, SELL T2 of part of it; deleting
   T1 is refused and names T2.
4. `delete_requires_confirm` — `/delete T1` without `confirm` changes
   nothing.
5. `restore_reverses_delete` — void then restore gives back the same
   positions and wallet.
6. `undo_voids_last_trade_and_its_cash` — and respects the FIFO check.
7. `delete_cash_entry_and_ipo_application` — `C` and `I` IDs void the right
   ledger; a voided IPO application no longer holds the IPO budget (skip if
   task 03 is not done).
8. `bare_number_means_trade` — `/delete 3` previews `T3`.
9. `unlinked_old_trade_warns_instead_of_guessing` — a trade with no linked
   cash row is voided alone and the reply carries the warning.
10. `cli_mutations_refuse_on_reader_device`.
11. `help_registry_covers_every_handled_command` — parse every
    `"/<name>"` the handler dispatches on and assert each has a registry
    entry, and every registry entry is actually handled. **This is the test
    that stops `/help` drifting again.**
12. `help_fits_one_telegram_message_or_is_chunked` — rendered `/help` is
    under 4096 characters after chunking, with balanced HTML tags.
13. `set_menu_payload_is_valid` — every command name is lowercase, 1–32
    characters, letters/digits/underscores only; every description is 1–256
    characters. Build the payload without calling the network.

## Do not do these

- **Do not hard-delete rows**, ever, from any command.
- **Do not bump `ruleset_version`.** This changes record-keeping, not which
  ideas get published.
- Do not match old trades to cash rows by amount or date. Unlinked stays
  unlinked, with a warning.
- Do not change fee, tax or FX arithmetic. Only make it skip voided rows.
- Do not touch the calls table (`data/calls.db`); the system's own call log
  is not owner-editable.

## Verify

```bash
python3 tests/run_tests.py
python3 scripts/portfolio.py help
python3 scripts/portfolio.py list
python3 scripts/portfolio.py check      # positions must match before/after a void+restore
```

Then in Telegram, against a test wallet:

```
/deposit 25000
/buy RELIANCE 2 1400 invest
/list
/delete T<id>
/delete T<id> confirm
/wallet                 # must be back to 25,000
/restore T<id>
/help
/help delete
```

Run `python3 scripts/portfolio.py set-menu` once and confirm the commands
appear in Telegram's `/` menu.

In the summary, state: how many `FROM txns` / `FROM cash_txns` readers you
found and changed (list them), whether existing rows had any links (they
should not), and anything you could not verify.

## Deliver

Per `00-context.md`: full implementation, the 13 tests, pasted test output,
the next `CHANGELOG-vX.Y.md` entry (call out the orphaned-cash fix), and
updated `docs/portfolio-and-tax.md` (command table, the delete/restore
flow), `docs/reference.md` (CLI commands, `set-menu`) and
`docs/operations.md` (reader devices refuse mutations). All internal links
must still resolve.