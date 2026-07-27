#!/usr/bin/env bash
# Installs the Market Sentinel schedule into cron (run INSIDE the
# environment where the pipeline lives — see README).
#
#   Mon–Fri 07:15 IST : daily digest  (lands on Telegram ~07:45–08:15,
#                       before NSE opens at 09:15)
#   Sunday  09:00 IST : scorecard + week-ahead + self-maintenance
set -euo pipefail
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"

TMP="$(mktemp)"
crontab -l 2>/dev/null | grep -v market-sentinel > "$TMP" || true
cat >> "$TMP" <<EOF
# --- market-sentinel ---
15 7 * * 1-5 bash $PROJECT/scripts/run_daily.sh  >> $PROJECT/out/cron.log 2>&1
0  9 * * 0   bash $PROJECT/scripts/run_weekly.sh >> $PROJECT/out/cron.log 2>&1
# portfolio commands: check Telegram every 15 min during waking hours
*/15 7-23 * * * cd $PROJECT && python3 scripts/portfolio.py poll >> $PROJECT/out/cron.log 2>&1
# --- market-sentinel end ---
EOF
crontab "$TMP"
rm "$TMP"
echo "Cron installed. Current crontab:"
crontab -l
