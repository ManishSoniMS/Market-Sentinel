#!/usr/bin/env bash
# ============================================================
# Market Sentinel — daily run (Mon–Fri, ~07:15 IST)
# 1. quant screen  2. Claude deep analysis  3. track  4. Telegram
# ============================================================
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
MODEL="$(grep '^model:' config.yaml | awk '{print $2}' | tr -d '"')"
LOG="out/run_$(date +%F).log"

fail() {
  echo "[FAIL] $1" | tee -a "$LOG"
  python3 scripts/send_telegram.py error "$1" || true
  exit 1
}

echo "=== Market Sentinel daily $(date) ===" | tee "$LOG"

# 1) evaluate yesterday's calls + export open positions for the analyst
python3 scripts/tracker.py evaluate >>"$LOG" 2>&1 || fail "tracker evaluate failed"
python3 scripts/tracker.py export   >>"$LOG" 2>&1 || fail "tracker export failed"

# 2) quantitative screen + market context (the slow step, ~5–10 min)
python3 scripts/screener.py >>"$LOG" 2>&1 || fail "screener failed"

# 3) Claude deep analysis (headless, on your Pro subscription).
#    Allowed tools: web search/fetch for news & valuation checks,
#    Read for input files, Write to produce out/report.json.
rm -f out/report.json
claude -p "Follow the instructions in scripts/analyst_prompt_daily.md exactly." \
  --model "$MODEL" \
  --allowedTools "WebSearch" "WebFetch" "Read" "Write" \
  --max-turns 40 \
  >>"$LOG" 2>&1 || fail "claude analysis failed"

[ -s out/report.json ] || fail "claude produced no report.json"
python3 -c "import json;json.load(open('out/report.json'))" \
  || fail "report.json is not valid JSON"

# 3.5) deterministic cost/tax enrichment — adds breakeven & net numbers,
#      drops ideas whose net edge is dust
python3 scripts/costs.py enrich >>"$LOG" 2>&1 || fail "cost enrichment failed"

# 4) log today's calls, then send
python3 scripts/tracker.py log >>"$LOG" 2>&1 || fail "tracker log failed"
python3 scripts/send_telegram.py daily >>"$LOG" 2>&1 || fail "telegram send failed"

echo "=== done $(date) ===" | tee -a "$LOG"
