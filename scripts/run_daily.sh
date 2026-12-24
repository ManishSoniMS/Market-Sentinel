#!/usr/bin/env bash
# ============================================================
# Market Sentinel — daily run (Mon–Fri, ~07:15 IST)
# 1. quant screen  2. Claude deep analysis  3. track  4. Telegram
# ============================================================
set -uo pipefail
# Tells CLAUDE.md (and the docs Stop hook) that this is the headless ANALYST,
# not a development session. Must be set before any `claude` call.
export MS_HEADLESS=1
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
# activate venv if present (cron does NOT source .bashrc)
[ -f .venv/bin/activate ] && source .venv/bin/activate
source scripts/lib_usage.sh        # per-stage and per-Claude-call usage log
# 0--) self-update FIRST, before the self-test and the calendar gate: pull the
#      latest code, verified, or keep the last good code (docs/operations.md)
source scripts/lib_update.sh
self_update_first "$@"
# config.yaml + the gitignored config.local.yaml, through the one loader
MODEL="$(python3 scripts/config_loader.py get model)"
FALLBACKS="$(python3 scripts/config_loader.py get model_fallbacks)"
LOG="out/run_$(date +%F).log"

fail() {
  echo "[FAIL] $1" | tee -a "$LOG"
  echo "── last 25 log lines (the real error is usually here): ──"
  tail -n 25 "$LOG"
  echo "──────────── run: bash scripts/doctor.sh ────────────────"
  stage send_telegram_error python3 scripts/send_telegram.py error "$1" || true
  usage_end india fail
  exit 1
}

echo "=== Market Sentinel daily $(date) ===" | tee "$LOG"
cat out/self_update.log >>"$LOG" 2>/dev/null; tail -n 1 out/self_update.log 2>/dev/null
usage_begin india

# 0-) self-check: a broken script must fail HERE, in two seconds, not after
#     ten minutes of screening and an LLM call. Money maths is tested too.
#     CRITICAL failures stop the run. ADVISORY warnings (setup/hygiene) do
#     NOT — they ride along to your phone instead, because withholding the
#     briefing to report a side issue is worse than the side issue.
rm -f out/health_warnings.txt
mkdir -p out
TEST_OUT="$(python3 tests/run_tests.py 2>&1)"
TEST_RC=$?
echo "$TEST_OUT" >>"$LOG"
if [ "$TEST_RC" -ne 0 ]; then
  echo "$TEST_OUT" | tail -n 40
  fail "self-test failed — the code is broken, so no report was generated. See the failures above."
fi
if echo "$TEST_OUT" | grep -q "advisory warning"; then
  echo "$TEST_OUT" | awk '/^  WARN /{print $2}' > out/health_warnings.txt
  echo "[selftest] advisory warnings present — flagged in the report" | tee -a "$LOG"
fi

# 0) market calendar gate: skip entirely on NSE holidays/weekends
#    (override for testing: bash scripts/run_daily.sh --force)
if [ "${1:-}" != "--force" ]; then
  stage market_calendar_gate python3 scripts/market_calendar.py gate >>"$LOG" 2>&1
  GATE=$?
  if [ "$GATE" -eq 3 ]; then
    echo "[calendar] NSE closed today (holiday/weekend) — skipping run." | tee -a "$LOG"
    exit 0
  fi
else
  stage market_calendar_status python3 scripts/market_calendar.py status >>"$LOG" 2>&1 || true
fi

# preflight: is claude installed and authenticated? (fast, no tools)
command -v claude >/dev/null || fail "claude CLI not found in PATH"
if ! claude -p "Reply with exactly: OK" --model haiku --max-turns 1 \
     >>"$LOG" 2>&1; then
  fail "claude CLI cannot run at all — most likely NOT LOGGED IN on this machine. Run: claude   (choose 'Log in with Claude account'). Details in log above."
fi

# 0.5) read any Telegram portfolio commands you sent, then export holdings
stage portfolio_poll python3 scripts/portfolio.py poll   >>"$LOG" 2>&1 || echo "[warn] portfolio poll failed" | tee -a "$LOG"
stage portfolio_export python3 scripts/portfolio.py export >>"$LOG" 2>&1 || echo "[warn] portfolio export failed" | tee -a "$LOG"
stage plan_capital python3 scripts/plan.py capital     >>"$LOG" 2>&1 || echo "[warn] planning capital failed" | tee -a "$LOG"
stage risk_analyse python3 scripts/risk.py analyse     >>"$LOG" 2>&1 || echo "[warn] risk analysis failed" | tee -a "$LOG"
stage compliance_snapshot python3 scripts/compliance.py snapshot >>"$LOG" 2>&1 || echo "[warn] FA snapshot failed" | tee -a "$LOG"
# yesterday's analysis names the still-open issues for the docs stage
[ -f out/ipo_analysis.json ] && cp out/ipo_analysis.json out/ipo_analysis_prev.json
rm -f out/ipo_analysis.json out/ipo.json
stage ipo_calendar python3 scripts/ipo.py calendar     >>"$LOG" 2>&1 || true
# offer documents for live issues (RHP -> pages.json); never blocks the run
stage ipo_docs python3 scripts/ipo.py docs         >>"$LOG" 2>&1 || echo "[warn] ipo document fetch failed" | tee -a "$LOG"
stage intl_analyse python3 scripts/intl.py analyse     >>"$LOG" 2>&1 || echo "[warn] intl analysis failed" | tee -a "$LOG"

# 1) evaluate yesterday's calls + export open positions for the analyst
stage tracker_repair python3 scripts/tracker.py repair   >>"$LOG" 2>&1 || true
stage tracker_evaluate python3 scripts/tracker.py evaluate >>"$LOG" 2>&1 || fail "tracker evaluate failed"
stage tracker_export python3 scripts/tracker.py export   >>"$LOG" 2>&1 || fail "tracker export failed"

# 2) quantitative screen + market context (the slow step, ~5–10 min)
stage screener python3 scripts/screener.py --markets india >>"$LOG" 2>&1 || fail "screener failed"

# 2.1) official exchange data (filed results, shareholding, deals, the daily
#      price file) through the fetch policy: a source whose domain is not on
#      scrape.allowed_domains is reported "not allowed" and never fetched.
stage official python3 scripts/official.py run >>"$LOG" 2>&1 || \
  echo "[warn] official data step failed" | tee -a "$LOG"

# 2.2) who reported in the last few sessions and how the price reacted. Runs
#      BEFORE lifecycle so fresh reporters get a rebuilt dossier. Failure
#      only warns; the scan marks itself blind and the report says so.
stage earnings_scan python3 scripts/earnings.py scan >>"$LOG" 2>&1 || \
  echo "[warn] earnings scan failed" | tee -a "$LOG"

# 2.5) past/present dossiers for everything the analyst will judge today.
#      Cached ~20h, so this is cheap on most days.
stage lifecycle_build python3 scripts/lifecycle.py build >>"$LOG" 2>&1 || \
  echo "[warn] lifecycle build failed — analyst will flag data gaps" | tee -a "$LOG"

# 2.6) value screen over the Sunday whole-universe dossiers plus today's
#      fresher ones -> out/value.json. Never blocks the run.
stage value python3 scripts/value.py >>"$LOG" 2>&1 || \
  echo "[warn] value screen failed — no value candidates today" | tee -a "$LOG"

# 2.65) world + market news: every feed collected, deduplicated into stories,
#       tagged with the channel each works through and the holdings it names
#       -> out/news.json (the analyst reads the clusters, never raw feeds).
#       Runs after value so candidates are tagged too. Failure only warns:
#       market_context.json then says news_blind and the report says so.
stage news python3 scripts/news.py india >>"$LOG" 2>&1 || \
  echo "[warn] news collection failed — news layer is blind today" | tee -a "$LOG"

# 2.66) chart analysis (levels, trend, setup labels) from the price store ->
#       out/charts.json; the brief carries one CHART line per name. Failure
#       only warns: the brief then simply has no CHART lines.
stage chart python3 scripts/chart.py run >>"$LOG" 2>&1 || \
  echo "[warn] chart analysis failed — no CHART lines today" | tee -a "$LOG"

# 2.7) pre-gate, analyst brief, research-cache housekeeping, lite decision.
#      Every step is best-effort and fails toward the FULL run: a failed
#      pre-gate means the analyst sees every candidate, a failed brief means
#      the analyst opens the full files, as before.
python3 scripts/research.py prune >>"$LOG" 2>&1 || true
stage pregate python3 scripts/pregate.py india >>"$LOG" 2>&1 || \
  echo "[warn] pre-gate failed — analyst sees every candidate" | tee -a "$LOG"
rm -f out/analyst_brief.json out/lite_run.json
MAXT="$(usage_turns india 40)"
PROMPT="Follow the instructions in scripts/analyst_prompt_daily.md exactly."
if python3 scripts/brief.py lite india >>"$LOG" 2>&1; then
  MAXT="$(python3 scripts/config_loader.py get lite_max_turns 12)"
  PROMPT="$PROMPT This is a LITE RUN: follow the section 'LITE RUN' of that prompt."
  echo "[lite] quiet day: holdings-only analyst run, --max-turns $MAXT" | tee -a "$LOG"
fi
echo "[claude] --max-turns $MAXT" | tee -a "$LOG"

# 3) Claude deep analysis (headless, on your Pro subscription).
#    Allowed tools: web search/fetch for news & valuation checks,
#    Read for input files, Write to produce out/report.json.
#    --output-format json: stdout is one JSON object (turns, tokens, cost) that
#    usage.py logs; the report itself is still the FILE the prompt writes, and
#    success is still decided by that file.
ANALYSIS_OK=0
CJSON="out/claude_last.json"
for M in $MODEL $FALLBACKS; do
  echo "[claude] trying model: $M" | tee -a "$LOG"
  rm -f out/report.json
  claude -p "$PROMPT" \
    --model "$M" \
    --allowedTools "WebSearch,WebFetch,Read,Write" \
    --max-turns "$MAXT" \
    --output-format json \
    >"$CJSON" 2>>"$LOG"
  cat "$CJSON" >>"$LOG" 2>/dev/null
  usage_claude "$M" "$CJSON" "$MAXT"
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
stage costs_enrich python3 scripts/costs.py enrich >>"$LOG" 2>&1 || fail "cost enrichment failed"
stage earnings_enrich python3 scripts/earnings.py enrich >>"$LOG" 2>&1 || echo "[warn] results block failed" | tee -a "$LOG"
# second chance for issues the analyst named that have no document yet
stage ipo_docs_late python3 scripts/ipo.py docs --late >>"$LOG" 2>&1 || true
stage ipo_enrich python3 scripts/ipo.py enrich   >>"$LOG" 2>&1 || echo "[warn] ipo enrich failed" | tee -a "$LOG"
stage plan_enrich python3 scripts/plan.py enrich  >>"$LOG" 2>&1 || echo "[warn] deployment math failed" | tee -a "$LOG"

# 4) log today's calls, then send
stage tracker_log python3 scripts/tracker.py log >>"$LOG" 2>&1 || fail "tracker log failed"
stage send_telegram_daily python3 scripts/send_telegram.py daily >>"$LOG" 2>&1 || fail "telegram send failed"
# one PNG per published pick (entry band, stop, target); best effort
stage chart_images python3 -c "import sys; sys.path.insert(0,'scripts'); import chart; chart.send_images('out/report.json')" >>"$LOG" 2>&1 || true

# snapshot today's report files for the GUI history; never fails a run
stage archive_reports python3 scripts/archive_reports.py >>"$LOG" 2>&1 || true

# the weekly catch-up below logs itself as its own run
usage_end india ok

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

# state sync: only reached if every step above succeeded
bash scripts/sync.sh push >>"$LOG" 2>&1 || echo "[warn] state sync failed" | tee -a "$LOG"

echo "=== done $(date) ===" | tee -a "$LOG"
