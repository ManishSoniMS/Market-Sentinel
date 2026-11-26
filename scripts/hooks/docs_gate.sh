#!/usr/bin/env bash
# Claude Code Stop hook: a development session may not finish while the docs
# are out of step with the code. Prints the drift list to stderr and exits 2,
# which tells Claude Code to keep working with that text as the reason.
#
#  - MS_HEADLESS=1 (the cron analyst): exit 0 at once. The analyst must never
#    be blocked or redirected by a docs check.
#  - Loop guard: if the same drift list was already returned on the previous
#    stop, let the session end and leave the list for the owner.
set -uo pipefail
[ "${MS_HEADLESS:-}" = "1" ] && exit 0

ROOT="${MS_DOCS_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}"
OUT="$(python3 "$ROOT/scripts/docs_check.py" 2>&1)" && exit 0

# hash of the drift list; portable (no GNU-only flags)
HASH="$(printf '%s' "$OUT" | cksum | awk '{print $1}')"
STAMP="${MS_DOCS_STAMP:-${TMPDIR:-/tmp}/ms_docs_gate_$(printf '%s' "$ROOT" | cksum | awk '{print $1}')}"
if [ -f "$STAMP" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$HASH" ]; then
  rm -f "$STAMP"
  echo "docs_gate: same drift as the last stop; not looping. Owner, please fix:" >&2
  echo "$OUT" >&2
  exit 0
fi
echo "$HASH" >"$STAMP"
{
  echo "Docs are out of step with the code. Fix every item below (see the"
  echo "impact map in CLAUDE.md Part B), then run python3 scripts/docs_check.py."
  echo
  echo "$OUT"
} >&2
exit 2
