#!/usr/bin/env bash
# ============================================================
# Market Sentinel — US pre-open run (~90 min before the NYSE bell)
#
# Cron fires TWO slots, 17:30 and 18:30 IST. Only the one that is really
# ~90 minutes before the US open gets past the gate, so the schedule
# self-corrects across US daylight saving with no edit:
#     EDT (late Mar-Oct):  19:00 IST open -> 17:30 slot runs
#     EST (Nov-mid Mar):   20:00 IST open -> 18:30 slot runs
#
# Override for testing:  bash scripts/run_us.sh --force
# ============================================================
set -uo pipefail
# Tells CLAUDE.md (and the docs Stop hook) that this is the headless ANALYST,
# not a development session. Must be set before any `claude` call.
export MS_HEADLESS=1
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
[ -f .venv/bin/activate ] && source .venv/bin/activate
source scripts/lib_usage.sh        # per-stage and per-Claude-call usage log
# 0--) self-update FIRST, before the self-test and the calendar gate: pull the
#      latest code, verified, or keep the last good code (docs/operations.md)
source scripts/lib_update.sh
self_update_first "$@"
# config.yaml + the gitignored config.local.yaml, through the one loader
MODEL="$(python3 scripts/config_loader.py get model)"
FALLBACKS="$(python3 scripts/config_loader.py get model_fallbacks)"
LOG="out/run_us_$(date +%F).log"
mkdir -p out

fail() {
  echo "[FAIL] $1" | tee -a "$LOG"
  echo "── last 25 log lines (the real error is usually here): ──"
  tail -n 25 "$LOG"
  echo "──────────── run: bash scripts/doctor.sh ────────────────"
  stage send_telegram_error python3 scripts/send_telegram.py error "US run: $1" || true
  usage_end us fail
  exit 1
}

echo "=== Market Sentinel US pre-open $(date) ===" | tee "$LOG"
cat out/self_update.log >>"$LOG" 2>/dev/null; tail -n 1 out/self_update.log 2>/dev/null
usage_begin us

# 0) the self-correcting slot gate (and the US holiday calendar)
if [ "${1:-}" != "--force" ]; then
  stage market_calendar_us_gate python3 scripts/market_calendar.py us_gate >>"$LOG" 2>&1
  if [ $? -eq 3 ]; then
    tail -n 2 "$LOG"
    exit 0                       # not this slot's turn, or market closed
  fi
else
  stage market_calendar_status python3 scripts/market_calendar.py status >>"$LOG" 2>&1 || true
fi

# 0-) self-test: critical failures stop the run, advisories ride along
rm -f out/health_warnings.txt
TEST_OUT="$(python3 tests/run_tests.py 2>&1)"
TEST_RC=$?
echo "$TEST_OUT" >>"$LOG"
if [ "$TEST_RC" -ne 0 ]; then
  echo "$TEST_OUT" | tail -n 40
  fail "self-test failed — no US report generated."
fi
if echo "$TEST_OUT" | grep -q "advisory warning"; then
  echo "$TEST_OUT" | awk '/^  WARN /{print $2}' > out/health_warnings.txt
fi

command -v claude >/dev/null || fail "claude CLI not found in PATH"
if ! claude -p "Reply with exactly: OK" --model haiku --max-turns 1 \
     >>"$LOG" 2>&1; then
  fail "claude CLI cannot run — most likely NOT LOGGED IN. Run: claude"
fi

# 1) refresh holdings, costs and compliance state
stage portfolio_poll python3 scripts/portfolio.py poll   >>"$LOG" 2>&1 || echo "[warn] poll failed" | tee -a "$LOG"
stage portfolio_export python3 scripts/portfolio.py export >>"$LOG" 2>&1 || echo "[warn] export failed" | tee -a "$LOG"
stage plan_capital python3 scripts/plan.py capital     >>"$LOG" 2>&1 || echo "[warn] planning capital failed" | tee -a "$LOG"
stage risk_analyse python3 scripts/risk.py analyse     >>"$LOG" 2>&1 || echo "[warn] risk failed" | tee -a "$LOG"
stage intl_analyse python3 scripts/intl.py analyse     >>"$LOG" 2>&1 || echo "[warn] intl failed" | tee -a "$LOG"
stage compliance_snapshot python3 scripts/compliance.py snapshot >>"$LOG" 2>&1 || true

# 2) evaluate and export open calls (US calls get judged on US closes)
stage tracker_repair python3 scripts/tracker.py repair   >>"$LOG" 2>&1 || true
stage tracker_evaluate python3 scripts/tracker.py evaluate >>"$LOG" 2>&1 || fail "tracker evaluate failed"
stage tracker_export python3 scripts/tracker.py export   >>"$LOG" 2>&1 || fail "tracker export failed"

# 3) fresh screen. The morning run's US rows are from the PREVIOUS US close,
#    which by the evening is up to 2.5 days stale — the whole reason this run
#    exists. --force overrides the "already scanned today" shortcut.
stage screener python3 scripts/screener.py --force --markets us >>"$LOG" 2>&1 || fail "screener failed"
stage earnings_scan python3 scripts/earnings.py scan   >>"$LOG" 2>&1 \
  || echo "[warn] earnings scan failed" | tee -a "$LOG"
stage lifecycle_build python3 scripts/lifecycle.py build  >>"$LOG" 2>&1 \
  || echo "[warn] lifecycle build failed" | tee -a "$LOG"
stage value python3 scripts/value.py            >>"$LOG" 2>&1 || true
# world + market news -> out/news.json (see run_daily.sh 2.65)
stage news python3 scripts/news.py us >>"$LOG" 2>&1 || \
  echo "[warn] news collection failed — news layer is blind today" | tee -a "$LOG"

# 3.5) pre-gate, analyst brief, research-cache housekeeping, lite decision.
#      Best-effort and failing toward the FULL run (see run_daily.sh).
python3 scripts/research.py prune >>"$LOG" 2>&1 || true
# chart analysis from the price store -> out/charts.json (CHART lines in the brief)
stage chart python3 scripts/chart.py run >>"$LOG" 2>&1 || \
  echo "[warn] chart analysis failed — no CHART lines today" | tee -a "$LOG"
stage pregate python3 scripts/pregate.py us >>"$LOG" 2>&1 || \
  echo "[warn] pre-gate failed — analyst sees every candidate" | tee -a "$LOG"
rm -f out/analyst_brief.json out/lite_run.json
MAXT="$(usage_turns us 35)"
PROMPT="Follow the instructions in scripts/analyst_prompt_us.md exactly."
if python3 scripts/brief.py lite us >>"$LOG" 2>&1; then
  MAXT="$(python3 scripts/config_loader.py get lite_max_turns 12)"
  PROMPT="$PROMPT This is a LITE RUN: follow the section 'LITE RUN' of that prompt."
  echo "[lite] quiet day: holdings-only analyst run, --max-turns $MAXT" | tee -a "$LOG"
fi
echo "[claude] --max-turns $MAXT" | tee -a "$LOG"

# 4) Claude: US-only analysis. --output-format json puts one JSON object on
#    stdout (turns, tokens, cost) for usage.py; the report is still the FILE
#    the prompt writes, and success is still decided by that file.
ANALYSIS_OK=0
CJSON="out/claude_last.json"
for M in $MODEL $FALLBACKS; do
  echo "[claude] trying model: $M" | tee -a "$LOG"
  rm -f out/report_us.json
  claude -p "$PROMPT" \
    --model "$M" \
    --allowedTools "WebSearch,WebFetch,Read,Write" \
    --max-turns "$MAXT" \
    --output-format json \
    >"$CJSON" 2>>"$LOG"
  cat "$CJSON" >>"$LOG" 2>/dev/null
  usage_claude "$M" "$CJSON" "$MAXT"
  if [ -s out/report_us.json ] && \
     python3 -c "import json;json.load(open('out/report_us.json'))" 2>/dev/null; then
    echo "[claude] success with model: $M" | tee -a "$LOG"
    ANALYSIS_OK=1
    break
  fi
  echo "[claude] model $M failed/unavailable — falling back" | tee -a "$LOG"
done
[ "$ANALYSIS_OK" -eq 1 ] || fail "claude US analysis failed on all models"

# 5) deterministic cost/tax enrichment, then log and send
stage costs_enrich python3 scripts/costs.py enrich --report report_us.json >>"$LOG" 2>&1 \
  || fail "cost enrichment failed"
stage earnings_enrich python3 scripts/earnings.py enrich --report report_us.json >>"$LOG" 2>&1 \
  || echo "[warn] results block failed" | tee -a "$LOG"
stage plan_enrich python3 scripts/plan.py enrich --report report_us.json >>"$LOG" 2>&1 \
  || echo "[warn] deployment math failed" | tee -a "$LOG"
stage tracker_log python3 scripts/tracker.py log --report report_us.json >>"$LOG" 2>&1 \
  || fail "tracker log failed"
stage send_telegram_us python3 scripts/send_telegram.py us >>"$LOG" 2>&1 || fail "telegram send failed"
stage chart_images python3 -c "import sys; sys.path.insert(0,'scripts'); import chart; chart.send_images('out/report_us.json')" >>"$LOG" 2>&1 || true

# snapshot today's report files for the GUI history; never fails a run
stage archive_reports python3 scripts/archive_reports.py >>"$LOG" 2>&1 || true

stage sync bash scripts/sync.sh push >>"$LOG" 2>&1 || echo "[warn] state sync failed" | tee -a "$LOG"
usage_end us ok
echo "=== done $(date) ===" | tee -a "$LOG"
