# v3.12 — docs that cannot drift

**Bug fixed:** docs drifted silently (`/help` missed `/fx`; "63/83 self-tests"
hard-coded in six places; ~25 config keys and 7 Telegram commands undocumented
in `docs/reference.md`).

## Changed
- `CLAUDE.md` split: mode switch, Part A (analyst, unchanged in meaning; now
  also forbids editing docs), Part B (condensed invariants + documentation
  contract and impact map). `docs/prompts/00-context.md` is now a pointer.
- `scripts/docs_check.py`: links/anchors (GitHub slug rule, no hyphen
  collapsing), config keys, scripts, CLI subcommands, Telegram commands,
  hard-coded counts, changelog mention of `ruleset_version`.
- `scripts/hooks/docs_gate.sh` + `.claude/settings.json`: `Stop` hook, exit 2
  with the drift list on stderr; exits 0 at once when `MS_HEADLESS=1`; loop
  guard lets an identical second stop through.
- `scripts/install_hooks.sh`: optional git pre-commit (docs_check + critical tests).
- All three `run_*.sh` export `MS_HEADLESS=1`.
- Docs: filled the drift the checker found; removed hard-coded test counts.
- Tests: 4 advisory (docs) + 5 critical (headless flag, no Edit/Bash for the
  analyst, CLAUDE.md structure, gate exits 0 headless, anchor rule).
  The meta-test allows `subprocess` for the gate test only (temp-dir fixture).

## Deliberately not changed
- `ruleset_version` (no selection change).
- Analyst tool grants: still `WebSearch,WebFetch,Read,Write`. Path-scoped
  `Write(out/**)` is reported (docs) to be ignored by Claude Code; the working
  form is `Edit(out/**)`, which would grant `Edit` and violate the
  no-Edit rule. Not tested headlessly.
- `--bare` not used: docs say it skips OAuth (needs an API key, forbidden) and
  skips CLAUDE.md and hooks.
- HARDENING.md and changelogs are exempt from the count check (history).
