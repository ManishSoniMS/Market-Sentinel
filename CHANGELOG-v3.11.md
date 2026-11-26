# v3.11 - list, delete and help for every registered entry

`ruleset_version` is **not** bumped (stays v2.6): this changes record-keeping,
not which ideas get published. `data/calls.db` is untouched.

## Bug fixed: deleting a trade left its cash mirror behind

`/buy` and `/sell` wrote a row to `txns` and a matching row to `cash_txns`, but
nothing linked them. `/delete 7` ran `DELETE FROM txns` only, so the wallet
stayed debited (or credited) for a trade that no longer existed. Confirmed in
code before fixing. Test: `delete_trade_voids_its_cash_mirror`.

## What changed

- **One ID scheme:** `T12` trade, `C5` cash, `I3` IPO application. A bare number
  still means a trade. IPO entries get a stable integer `id` (existing entries
  are numbered once and persisted).
- **Soft delete:** nullable `voided_at` on `txns`, `cash_txns` and IPO entries
  (additive migrations, no stored row altered). Nothing is erased. Re-recording
  an open IPO application now updates it in place instead of dropping the old
  entry, so no command hard-deletes anything.
- **Link:** nullable `cash_txns.txn_id`, written by `/buy`, `/sell` and
  `/ipo allotted`. Voiding a trade voids its cash row in one database
  transaction; `/restore` brings back only the cash rows voided with it.
- **Readers that now skip voided rows** (10 `FROM txns` queries, 2 `FROM cash_txns` queries, plus the IPO file):
  `portfolio.py` `lots_for`, `realized_for_sale`, `positions` (ticker list and
  rows), `realized_summary`, `check` (count and listing);
  `plan.py` `open_lots`, `realised_this_fy` (ticker list and rows),
  `cash_balance`; `ipo.py` `wallet_inr` and `open_applications` /
  `sweep_applications`. `compliance.py` reads only `out/portfolio.json`, which
  is built from the fixed `positions()`.
- **Safety:** two-step `/delete` (preview then `confirm`); a BUY with dependent
  sells is refused and the SELLs named; a restore that would oversell is
  refused; deposits may be voided into a negative wallet with the balance stated;
  already-voided points to `/restore`. `/undo` voids the last trade and its cash
  row with the same FIFO check, no confirm step.
- **Old trades have no link.** They are voided alone with the warning
  "Cash entry for this trade was recorded before linking existed...". No
  matching by amount or date. In the live ledger none of the 4 existing cash
  rows is linked, as expected.
- **Commands:** `/list [n|trades|cash|ipo|voided]` (aliases t c i v),
  `/delete`, `/restore`, `/undo`, `/help [command|cli]`. Terminal:
  `portfolio.py list|delete [--yes]|restore|help|set-menu`, sharing the same
  functions. Terminal deletes and restores refuse on a `reader` device.
- **Help cannot go stale:** the hand-written `HELP` string is replaced by one
  `COMMANDS` registry (plus a `CLI_COMMANDS` list). A test parses every
  `"/name"` the handler dispatches on and fails if the registry and handler
  disagree. Replies are now sent through `send_telegram.chunk_message`.
- **Menu:** run `python3 scripts/portfolio.py set-menu` **once** (and again
  whenever commands change) so commands show when you type `/` in Telegram.
  It is never called automatically.

## Tests

13 new critical tests; fixtures in temp directories only.

## Deliberately not changed

- Fee, tax and FX arithmetic: readers only skip voided rows.
- `scripts/doctor.sh` still counts all `txns` rows (a diagnostic; it also runs
  before the migration on an old database).
- Trades and cash rows already in the ledger are not back-linked.
