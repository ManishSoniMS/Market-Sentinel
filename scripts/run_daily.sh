#!/usr/bin/env bash
# ============================================================
# Market Sentinel — daily run (Mon–Fri, ~07:15 IST)
# 1. quant screen  2. Claude deep analysis  3. track  4. Telegram
# ============================================================
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
# activate venv if present (cron does NOT source .bashrc)
[ -f .venv/bin/activate ] && source .venv/bin/activate
MODEL="$(grep '^model:' config.yaml | awk '{print $2}' | tr -d '"')"
FALLBACKS="$(grep '^model_fallbacks:' config.yaml | cut -d\" -f2)"
LOG="out/run_$(date +%F).log"

fail() {
  echo "[FAIL] $1" | tee -a "$LOG"
  echo "── last 25 log lines (the real error is usually here): ──"
  tail -n 25 "$LOG"
  echo "──────────── run: bash scripts/doctor.sh ────────────────"
  python3 scripts/send_telegram.py error "$1" || true
  exit 1
}

echo "=== Market Sentinel daily $(date) ===" | tee "$LOG"

# 0) market calendar gate: skip entirely on NSE holidays/weekends
#    (override for testing: bash scripts/run_daily.sh --force)
if [ "${1:-}" != "--force" ]; then
  python3 scripts/market_calendar.py gate >>"$LOG" 2>&1
  GATE=$?
  if [ "$GATE" -eq 3 ]; then
    echo "[calendar] NSE closed today (holiday/weekend) — skipping run." | tee -a "$LOG"
    exit 0
  fi
else
  python3 scripts/market_calendar.py status >>"$LOG" 2>&1 || true
fi

# preflight: is claude installed and authenticated? (fast, no tools)
command -v claude >/dev/null || fail "claude CLI not found in PATH"
if ! claude -p "Reply with exactly: OK" --model haiku --max-turns 1 \
     >>"$LOG" 2>&1; then
  fail "claude CLI cannot run at all — most likely NOT LOGGED IN on this machine. Run: claude   (choose 'Log in with Claude account'). Details in log above."
fi

# 0.5) read any Telegram portfolio commands you sent, then export holdings
python3 scripts/portfolio.py poll   >>"$LOG" 2>&1 || echo "[warn] portfolio poll failed" | tee -a "$LOG"
python3 scripts/portfolio.py export >>"$LOG" 2>&1 || echo "[warn] portfolio export failed" | tee -a "$LOG"

# 1) evaluate yesterday's calls + export open positions for the analyst
python3 scripts/tracker.py evaluate >>"$LOG" 2>&1 || fail "tracker evaluate failed"
python3 scripts/tracker.py export   >>"$LOG" 2>&1 || fail "tracker export failed"

# 2) quantitative screen + market context (the slow step, ~5–10 min)
python3 scripts/screener.py >>"$LOG" 2>&1 || fail "screener failed"

# 3) Claude deep analysis (headless, on your Pro subscription).
#    Allowed tools: web search/fetch for news & valuation checks,
#    Read for input files, Write to produce out/report.json.
ANALYSIS_OK=0
for M in $MODEL $FALLBACKS; do
  echo "[claude] trying model: $M" | tee -a "$LOG"
  rm -f out/report.json
  claude -p "Follow the instructions in scripts/analyst_prompt_daily.md exactly." \
    --model "$M" \
    --allowedTools "WebSearch,WebFetch,Read,Write" \
    --max-turns 40 \
    >>"$LOG" 2>&1
  if [ -s out/report.json ] && \
     python3 -c "import json;json.load(open('out/report.json'))" 2>/dev/null; then
    echo "[claude] success with model: $M" | tee -a "$LOG"
    ANALYSIS_OK=1
    break
  fi
  echo "[claude] model $M failed/unavailable — falling back" | tee -a "$LOG"
done
[ "$ANALYSIS_OK" -eq 1 ] || fail "claude analysis failed on all models: $MODEL $FALLBACKS"

# 3.5) deterministic cost/tax enrichment — adds breakeven & net numbers,
#      drops ideas whose net edge is dust
python3 scripts/costs.py enrich >>"$LOG" 2>&1 || fail "cost enrichment failed"

# 4) log today's calls, then send
python3 scripts/tracker.py log >>"$LOG" 2>&1 || fail "tracker log failed"
python3 scripts/send_telegram.py daily >>"$LOG" 2>&1 || fail "telegram send failed"

# weekly catch-up: if the Sunday run was missed (phone off etc), run it now
LAST_WEEKLY_FILE="data/.last_weekly"
NEED_WEEKLY=0
if [ ! -f "$LAST_WEEKLY_FILE" ]; then
  NEED_WEEKLY=1
else
  # portable across macOS (BSD stat) / Linux / Android: use Python mtime
  MTIME="$(python3 -c "import os;print(int(os.path.getmtime('$LAST_WEEKLY_FILE')))" 2>/dev/null || echo 0)"
  AGE=$(( ( $(date +%s) - MTIME ) / 86400 ))
  [ "$AGE" -ge 8 ] && NEED_WEEKLY=1
fi
if [ "$NEED_WEEKLY" -eq 1 ]; then
  echo "[catch-up] weekly run overdue — running it now" | tee -a "$LOG"
  bash scripts/run_weekly.sh >>"$LOG" 2>&1 || true
fi

echo "=== done $(date) ===" | tee -a "$LOG"
