# v3.22 — one-page command index, CLAUDE.md upkeep rules

**Epoch: unchanged.** Documentation and a docs check only. No gate, rate,
threshold or `ruleset_version` changed; no published idea is affected.

## What changed
- `docs/commands.md` (new): every Telegram, terminal and shell command in one
  place, each row linked to the guide that explains it. `docs/reference.md`
  stays the full syntax source; the new page is the map.
- `README.md` and `docs/reference.md` link to it.
- `CLAUDE.md`: the impact map now lists `docs/commands.md` and
  `docs/sources.md`; two rules say to keep the command index in step and to
  update `CLAUDE.md` when a rule or workflow changes; a short graphify
  section records the query-first, `--update`-after-changes workflow.
- `scripts/docs_check.py`: the Telegram-command check also requires every
  registry command to appear in `docs/commands.md`, so the new page cannot
  drift silently.

## Not verified
- The shell-command rows were copied from the existing command index, which
  `docs_check.py` already checks. No command was executed for this change.
