# Task 05 — Documentation that keeps itself in step with the code

Prerequisite: read `docs/prompts/00-context.md` first. After this task that
file becomes a pointer, because its rules move into `CLAUDE.md`.

Run this task **before** tasks 06 and 07, so they are built under the new
rules.

---

## The problem

1. Docs drift. Real examples already in the repo: `/help` missed `/fx`; the
   README, setup guide and operations guide all hard-code "63 self-tests",
   which is wrong after every task; config keys added in tasks 01–04 may not
   be in `docs/reference.md`.
2. `CLAUDE.md` serves **two different readers**, and a rule written for one
   is dangerous for the other:
    - **The headless analyst**, started by cron via `claude -p "Follow the
     instructions in scripts/analyst_prompt_*.md"`. It must only write its
      output files and must **never** edit code, config or docs.
    - **Development sessions** (the owner running Claude Code to change the
      project). These must update docs whenever they change code.

   If "update all documentation after a change" is added naively, the
   analyst reads it too, at 07:15, with Write permission.

## Goal

Make documentation updates part of every development change, enforced by
checks that fail loudly, while making sure the analyst can never touch docs.
"Updates itself" here means: **no development session can finish while the
docs are out of step**, and the session is told exactly what to fix.

## 1. Split `CLAUDE.md` into two parts with an explicit mode switch

Structure:

```
# Market Sentinel — instructions for Claude

## Which part applies to you
- If you were started with "Follow the instructions in
  scripts/analyst_prompt_*.md", or the environment variable MS_HEADLESS=1
  is set, you are the ANALYST. Obey Part A only. Ignore Part B entirely.
- Otherwise you are in a DEVELOPMENT session. Obey Part B.

## Part A — Analyst runs
(the current CLAUDE.md content, unchanged in meaning)

## Part B — Development sessions
(the invariants from docs/prompts/00-context.md, condensed)
(the documentation contract, below)
```

- Set `export MS_HEADLESS=1` near the top of `run_daily.sh`, `run_us.sh` and
  `run_weekly.sh`.
- Keep the whole file under ~220 lines. It is loaded on **every** cron run,
  so every line costs Pro usage twice a day. Condense `00-context.md`; do not
  paste it. Check whether the installed `claude` CLI has an option to skip
  project instructions for a headless run (look at `claude --help`). If it
  does and it is reliable, report it and recommend it, but do not depend on
  it; the mode switch must work on its own.
- Replace the body of `docs/prompts/00-context.md` with a short note that the
  rules now live in `CLAUDE.md` Part B, so older task prompts that say "read
  00-context.md" still lead somewhere correct.

## 2. The documentation contract (goes into Part B)

Write it as rules a development session must follow, including this
**impact map** (fill it in from the real file map; this is the starting
point):

| If you change… | Update… |
|---|---|
| any `config.yaml` key | `docs/reference.md` config section; the guide that explains the feature |
| a Telegram command | the command registry (help), `docs/portfolio-and-tax.md`, `docs/reference.md` |
| a CLI subcommand or a new script | `docs/reference.md` command index and file map |
| a gate in `costs.py` | `docs/how-it-works.md` gate list, `docs/reports.md` funnel labels |
| tax, fees or FX | `docs/portfolio-and-tax.md`, `docs/how-it-works.md` tax table |
| a report block or its wording | `docs/reports.md` |
| run order in a `run_*.sh` | `docs/run-india.md` or `docs/run-us.md`, `docs/how-it-works.md` diagram |
| setup, install or cron | `docs/setup.md`, `docs/operations.md` |
| an item in `HARDENING.md` is fixed | mark it done in `HARDENING.md`, with the baseline figure |

Further rules:

- Docs are updated **in the same change** as the code, never "later".
- **No hard-coded counts** in docs (number of tests, lines, scripts). Say
  "the self-test suite", or write the count in one place that the docs check
  verifies. Remove the existing "63" mentions.
- Every change gets a `CHANGELOG-vX.Y.md`.
- `docs/prompts/` holds historic task prompts. They are **not** documentation
  and are excluded from the checks.
- A session ends by running `python3 scripts/docs_check.py` and showing the
  result.

## 3. `scripts/docs_check.py` — the drift detector

Deterministic, standard library only, runs in under 2 seconds, no network.
Prints each problem as `file:line — what is wrong — suggested fix`, and exits
non-zero if any are found. Checks:

1. **Links and anchors** in every `.md` outside `docs/prompts/`, `out/`,
   `.venv/`. Use GitHub's anchor rule: lowercase, remove punctuation (an em
   dash disappears), **each space becomes a hyphen with no collapsing**, so
   `## Part 1 — Prepare` → `#part-1--prepare`. (A checker that collapses
   repeated hyphens reports false failures; that has already happened here.)
2. **Config keys**: every key path in `config.yaml` (e.g.
   `geometry.patient_entry_x_atr`) has its leaf key mentioned in
   `docs/reference.md`. List keys deliberately left out in a small allowlist
   inside the script, with the reason.
3. **Scripts**: every file in `scripts/` appears in the `docs/reference.md`
   file map.
4. **CLI subcommands**: for each script, the subcommands it dispatches
   (parse the `__main__` dispatch: dict keys and `cmd == "..."` comparisons)
   appear in `docs/reference.md`.
5. **Telegram commands**: if the command registry from task 04 exists, every
   command in it appears in `docs/portfolio-and-tax.md` and
   `docs/reference.md`.
6. **Hard-coded counts**: flag any `\d+ (self-)?tests?` in docs.
7. **Changelog**: if `ruleset_version` in `config.yaml` is not mentioned in
   any `CHANGELOG-*.md`, flag it.

## 4. Make the check run automatically

**In development sessions — a Claude Code hook.** Add a committed
`.claude/settings.json` with a `Stop` hook that runs a small script,
`scripts/hooks/docs_gate.sh`:

- If `MS_HEADLESS=1`, exit 0 immediately (the analyst must never be blocked
  or redirected by this).
- Otherwise run `python3 scripts/docs_check.py`. If it finds drift, exit
  with the code that tells Claude Code to **continue working** and pass the
  drift list as the reason, so the session fixes the docs before finishing.
- Guard against an endless loop: if the same drift list was already returned
  on the previous stop in this session, let the session stop and print the
  list for the owner instead.

**Hook format and exit-code meaning change between Claude Code versions.**
Before writing it, check the current documentation for the installed version
(the built-in Claude Code guide agent can answer this). Report the version
and the exact format you used. If `Stop` hooks are not supported, say so and
fall back to the git hook below only.

**On commits — a git pre-commit hook.** Add `scripts/install_hooks.sh`,
which installs a pre-commit hook running `docs_check.py` and the critical
self-tests (`python3 tests/run_tests.py --critical-only` if that flag
exists; check). Do not install it automatically. Document it in
`docs/operations.md`.

## 5. Make sure the analyst cannot write docs

The run scripts currently pass `--allowedTools "WebSearch,WebFetch,Read,Write"`.
`Write` is needed for `out/*.json` and `data/lessons.md`, but nothing stops
it writing `docs/` or `scripts/`.

- Check whether the installed CLI supports path-scoped permission rules (for
  example `Write(out/**)`). If it does, scope Write to `out/**` and
  `data/lessons.md` in all three run scripts, and prove it with a headless
  test call that tries to write elsewhere and is refused.
- If it does not, keep the current flags, rely on the Part A rules, and say
  so plainly in the summary.

## Tests

Docs drift does not make any number wrong, so the docs checks are
**advisory** (they reach Telegram under 🔧 SYSTEM HEALTH and never block a
report). The safety checks are **critical**.

Advisory:

1. `docs_links_and_anchors_resolve`
2. `docs_cover_every_config_key`
3. `docs_cover_every_script_and_subcommand`
4. `docs_have_no_hard_coded_test_counts`

Critical (code and config only):

5. `run_scripts_mark_themselves_headless` — all three set `MS_HEADLESS=1`
   before the `claude` call.
6. `analyst_never_gets_edit_or_bash` — no run script grants `Edit`,
   `MultiEdit` or `Bash` to the analyst.
7. `claude_md_has_both_parts_and_the_mode_switch` — the file contains the
   switch, Part A and Part B, and Part A still says never edit code, config
   or the database.
8. `docs_gate_exits_clean_when_headless` — run the hook script with
   `MS_HEADLESS=1` and a deliberately broken doc fixture; it must exit 0.
9. `docs_check_github_anchor_rule` — `## Part 1 — Prepare` must resolve as
   `#part-1--prepare`, and `#part-1-prepare` must not.

Test 8 needs a temp directory with a fixture `.md`; that is fine, it is a
fixture, not the real data.

## Do not do these

- Do not let the analyst (Part A) edit anything outside its output files.
- Do not delete `docs/prompts/`; they are the project's change history.
- Do not bump `ruleset_version`.
- Do not rewrite docs beyond what the drift check and the count removal
  require. Fix what is wrong; leave the rest.

## Verify

```bash
python3 scripts/docs_check.py          # fix everything it reports
python3 tests/run_tests.py
MS_HEADLESS=1 bash scripts/hooks/docs_gate.sh; echo $?   # must be 0
bash scripts/run_daily.sh --force       # analyst unaffected
```

Then deliberately break a link in a doc, end a Claude Code session, and
confirm the hook sends the session back to fix it. Revert the break.

## Deliver

Full implementation, pasted output of `docs_check.py` (clean) and the test
run, `CHANGELOG-vX.Y.md`, the Claude Code version and hook format used,
whether path-scoped Write worked, and anything you could not verify.