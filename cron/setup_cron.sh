#!/usr/bin/env bash
# Installs the Market Sentinel schedule into cron (run INSIDE the
# environment where the pipeline lives — see README).
#
#   Mon–Fri 07:15 IST : INDIA pre-open digest (lands ~07:45–08:15, before
#                       NSE opens at 09:15)
#   Mon–Fri 17:30 and 18:30 IST : US pre-open digest. BOTH slots are
#                       installed on purpose and only ONE runs per day:
#                       India has no daylight saving and the US does, so the
#                       US open moves between 19:00 and 20:00 IST. The gate
#                       in market_calendar.py lets through only the slot
#                       that is really ~90 minutes before the bell, so the
#                       schedule corrects itself in March and November with
#                       no edit. Check it any time with:
#                           python3 scripts/market_calendar.py us
#   Sunday  09:00 IST : scorecard + week-ahead + self-maintenance
set -euo pipefail
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"

TMP="$(mktemp)"
crontab -l 2>/dev/null | grep -v market-sentinel > "$TMP" || true
cat >> "$TMP" <<EOF
# --- market-sentinel ---
# India pre-open (NSE opens 09:15 IST)
15 7  * * 1-5 bash $PROJECT/scripts/run_daily.sh  >> $PROJECT/out/cron.log 2>&1
# US pre-open — two slots, self-gating across US DST (only one runs per day)
30 17 * * 1-5 bash $PROJECT/scripts/run_us.sh     >> $PROJECT/out/cron.log 2>&1
30 18 * * 1-5 bash $PROJECT/scripts/run_us.sh     >> $PROJECT/out/cron.log 2>&1
# Sunday review
0  9  * * 0   bash $PROJECT/scripts/run_weekly.sh >> $PROJECT/out/cron.log 2>&1
# portfolio commands: check Telegram every 15 min during waking hours
*/15 7-23 * * * cd $PROJECT && python3 scripts/portfolio.py poll >> $PROJECT/out/cron.log 2>&1
# --- market-sentinel end ---
EOF
crontab "$TMP"
rm "$TMP"
echo "Cron installed. Current crontab:"
crontab -l
echo
echo "US session schedule as this machine sees it:"
python3 "$PROJECT/scripts/market_calendar.py" us || true
