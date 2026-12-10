#!/usr/bin/env bash
# ============================================================
# Market Sentinel — safe self-update. The FIRST step of run_daily.sh,
# run_us.sh and run_weekly.sh: pull the latest code from GitHub, verify it
# with the critical self-tests, roll back if they fail. Every decision is in
# scripts/self_update.py (docs/operations.md, "Self-update").
#
#   bash scripts/self_update.sh --dry-run      print the decision only: no
#                                              lock, merge, tests or writes
#                                              (it does fetch)
#   bash scripts/self_update.sh --run-pid PID  what the run scripts call
#
# Exit 0: code unchanged. Exit 10: code changed, the caller restarts itself.
# Anything else from Python is turned into 0: an update problem must never
# cost the morning report; the run's own self-test still guards it.
# ============================================================
set -uo pipefail
cd "$(dirname "$0")/.."
[ -f .venv/bin/activate ] && source .venv/bin/activate
python3 scripts/self_update.py "$@"
rc=$?
case "$rc" in
  0|10) exit "$rc" ;;
  *) echo "[self-update] exited $rc — running the current code unchanged"
     exit 0 ;;
esac
