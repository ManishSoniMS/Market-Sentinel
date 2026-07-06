#!/usr/bin/env bash
# ============================================================
# Market Sentinel — Sunday run (~09:00 IST)
# scorecard + week-ahead + self-maintenance (model & universe refresh)
# ============================================================
set -uo pipefail
cd "$(dirname "$0")/.."
MODEL="$(grep '^model:' config.yaml | awk '{print $2}' | tr -d '"')"
LOG="out/run_weekly_$(date +%F).log"

fail() {
  echo "[FAIL] $1" | tee -a "$LOG"
  python3 scripts/send_telegram.py error "$1" || true
  exit 1
}

echo "=== Market Sentinel weekly $(date) ===" | tee "$LOG"

# --- self-maintenance -------------------------------------------------
# Keep Claude Code itself on the latest version. Because config.yaml uses
# a model ALIAS (e.g. "sonnet"), new model releases in that family are
# picked up automatically — best reasoning, no code change.
claude update >>"$LOG" 2>&1 || echo "[warn] claude update failed" | tee -a "$LOG"
python3 scripts/fetch_universe.py >>"$LOG" 2>&1 \
  || echo "[warn] universe refresh failed, using cache" | tee -a "$LOG"

# --- scorecard --------------------------------------------------------
python3 scripts/tracker.py evaluate >>"$LOG" 2>&1 || fail "tracker evaluate failed"
python3 scripts/tracker.py export   >>"$LOG" 2>&1 || fail "tracker export failed"
python3 scripts/tracker.py export_closed >>"$LOG" 2>&1 || fail "tracker export_closed failed"
python3 scripts/screener.py         >>"$LOG" 2>&1 \
  || echo "[warn] context refresh failed" | tee -a "$LOG"
python3 scripts/scorecard.py        >>"$LOG" 2>&1 || fail "scorecard failed"

# --- week ahead (Claude) ----------------------------------------------
rm -f out/week_ahead.json
claude -p "Follow the instructions in scripts/analyst_prompt_weekly.md exactly." \
  --model "$MODEL" \
  --allowedTools "WebSearch" "WebFetch" "Read" "Write" \
  --max-turns 30 \
  >>"$LOG" 2>&1 || echo "[warn] week-ahead failed" | tee -a "$LOG"

# --- send ---------------------------------------------------------------
python3 scripts/send_telegram.py weekly >>"$LOG" 2>&1 || fail "telegram send failed"

# housekeeping: keep last 30 logs
ls -1t out/run_*.log 2>/dev/null | tail -n +31 | xargs -r rm -f
echo "=== done $(date) ===" | tee -a "$LOG"
