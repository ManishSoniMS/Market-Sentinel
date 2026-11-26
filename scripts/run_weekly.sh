#!/usr/bin/env bash
# ============================================================
# Market Sentinel — Sunday run (~09:00 IST)
# scorecard + week-ahead + self-maintenance (model & universe refresh)
# ============================================================
set -uo pipefail
# Tells CLAUDE.md (and the docs Stop hook) that this is the headless ANALYST,
# not a development session. Must be set before any `claude` call.
export MS_HEADLESS=1
cd "$(dirname "$0")/.."
# activate venv if present (cron does NOT source .bashrc)
[ -f .venv/bin/activate ] && source .venv/bin/activate
# Safe to run ANY day, any time — the scorecard always covers the trailing
# 7 days and lessons cover calls closed since the last run.
MODEL="$(grep '^model:' config.yaml | awk '{print $2}' | tr -d '"')"
FALLBACKS="$(grep '^model_fallbacks:' config.yaml | cut -d\" -f2)"
LOG="out/run_weekly_$(date +%F).log"

fail() {
  echo "[FAIL] $1" | tee -a "$LOG"
  echo "── last 25 log lines (the real error is usually here): ──"
  tail -n 25 "$LOG"
  python3 scripts/send_telegram.py error "$1" || true
  exit 1
}

echo "=== Market Sentinel weekly $(date) ===" | tee "$LOG"

# self-check first: a broken script must fail in seconds, not after the
# scorecard has written half a report. Advisory (setup/hygiene) warnings are
# carried into the report rather than blocking it.
rm -f out/health_warnings.txt
mkdir -p out
TEST_OUT="$(python3 tests/run_tests.py 2>&1)"
TEST_RC=$?
echo "$TEST_OUT" >>"$LOG"
if [ "$TEST_RC" -ne 0 ]; then
  echo "$TEST_OUT" | tail -n 40
  fail "self-test failed — code is broken, weekly report not generated."
fi
if echo "$TEST_OUT" | grep -q "advisory warning"; then
  echo "$TEST_OUT" | awk '/^  WARN /{print $2}' > out/health_warnings.txt
fi

# --- self-maintenance -------------------------------------------------
# Keep Claude Code itself on the latest version. Because config.yaml uses
# a model ALIAS (e.g. "sonnet"), new model releases in that family are
# picked up automatically — best reasoning, no code change.
claude update >>"$LOG" 2>&1 || echo "[warn] claude update failed" | tee -a "$LOG"
python3 scripts/fetch_universe.py >>"$LOG" 2>&1 \
  || echo "[warn] universe refresh failed, using cache" | tee -a "$LOG"

# --- scorecard --------------------------------------------------------
python3 scripts/portfolio.py poll   >>"$LOG" 2>&1 || true
python3 scripts/portfolio.py export >>"$LOG" 2>&1 || true
python3 scripts/tracker.py repair   >>"$LOG" 2>&1 || true
python3 scripts/tracker.py evaluate >>"$LOG" 2>&1 || fail "tracker evaluate failed"
python3 scripts/tracker.py export   >>"$LOG" 2>&1 || fail "tracker export failed"
python3 scripts/tracker.py export_closed >>"$LOG" 2>&1 || fail "tracker export_closed failed"
python3 scripts/screener.py         >>"$LOG" 2>&1 \
  || echo "[warn] context refresh failed" | tee -a "$LOG"
python3 scripts/risk.py analyse     >>"$LOG" 2>&1 || echo "[warn] risk analysis failed" | tee -a "$LOG"
python3 scripts/intl.py analyse     >>"$LOG" 2>&1 || echo "[warn] intl analysis failed" | tee -a "$LOG"
python3 scripts/attribution.py report >>"$LOG" 2>&1 || echo "[warn] attribution failed" | tee -a "$LOG"
python3 scripts/compliance.py snapshot >>"$LOG" 2>&1 || true
python3 scripts/compliance.py status   >>"$LOG" 2>&1 || echo "[warn] compliance failed" | tee -a "$LOG"
python3 scripts/lifecycle.py build  >>"$LOG" 2>&1 \
  || echo "[warn] lifecycle build failed" | tee -a "$LOG"
python3 scripts/scorecard.py        >>"$LOG" 2>&1 || fail "scorecard failed"

# --- week ahead (Claude) ----------------------------------------------
for M in $MODEL $FALLBACKS; do
  echo "[claude] trying model: $M" | tee -a "$LOG"
  rm -f out/week_ahead.json
  claude -p "Follow the instructions in scripts/analyst_prompt_weekly.md exactly." \
    --model "$M" \
    --allowedTools "WebSearch,WebFetch,Read,Write" \
    --max-turns 30 \
    >>"$LOG" 2>&1
  [ -s out/week_ahead.json ] && { echo "[claude] success with $M" | tee -a "$LOG"; break; }
  echo "[claude] model $M failed — falling back" | tee -a "$LOG"
done

# --- send ---------------------------------------------------------------
python3 scripts/send_telegram.py weekly >>"$LOG" 2>&1 || fail "telegram send failed"

mkdir -p data && touch data/.last_weekly

# weekly: sync state + send an off-site backup copy to Telegram
bash scripts/sync.sh push >>"$LOG" 2>&1 || echo "[warn] state sync failed" | tee -a "$LOG"
python3 scripts/state.py telegram >>"$LOG" 2>&1 || true

# housekeeping: keep last 30 logs
ls -1t out/run_*.log 2>/dev/null | tail -n +31 | xargs -r rm -f
echo "=== done $(date) ===" | tee -a "$LOG"
