#!/usr/bin/env bash
# ============================================================
# Market Sentinel — doctor. Run this FIRST when anything fails:
#   bash scripts/doctor.sh
# Prints PASS/FAIL for every requirement with the exact fix.
# ============================================================
cd "$(dirname "$0")/.." 2>/dev/null
PASS=0; FAIL=0
ok()   { echo "  ✅ $1"; PASS=$((PASS+1)); }
bad()  { echo "  ❌ $1"; echo "     FIX: $2"; FAIL=$((FAIL+1)); }

echo "── Environment ─────────────────────────────────────────"
case "$(uname -o 2>/dev/null)" in
  Android)
    bad "You are in raw Termux, NOT inside Ubuntu (proot)" \
        "Run: proot-distro login ubuntu   — then cd ~/market-sentinel and retry. \
The pipeline must run INSIDE Ubuntu; raw Termux python lacks pandas/numpy wheels." ;;
  *GNU/Linux*|*Linux*)
    ok "Inside a Linux environment (proot Ubuntu or similar)" ;;
  *) ok "OS: $(uname -a | cut -c1-60)" ;;
esac

command -v python3 >/dev/null && ok "python3: $(python3 --version 2>&1)" \
  || bad "python3 missing" "apt update && apt install -y python3 python3-pip python3-venv"

if [ -f .venv/bin/activate ]; then
  source .venv/bin/activate && ok "venv found and activated"
else
  bad "venv missing at .venv/" \
      "python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
fi

echo "── Python packages ─────────────────────────────────────"
for m in yfinance pandas numpy feedparser requests yaml dotenv; do
  python3 - <<EOF 2>/dev/null && ok "package: $m" || bad "package missing/broken: $m" \
  "source .venv/bin/activate && pip install -r requirements.txt ; if lxml fails: apt install -y build-essential python3-dev libxml2-dev libxslt1-dev"
import importlib; importlib.import_module("$m".replace("dotenv","dotenv"))
EOF
done

echo "── Network & certificates ──────────────────────────────"
python3 - <<'EOF' 2>/dev/null && ok "HTTPS to Yahoo Finance works" \
  || bad "HTTPS fetch failed (DNS or SSL certs)" \
  "apt install -y ca-certificates; if DNS broken in proot: echo 'nameserver 8.8.8.8' > /etc/resolv.conf"
import requests; r=requests.get("https://query1.finance.yahoo.com", timeout=15)
EOF
python3 - <<'EOF' 2>/dev/null && ok "HTTPS to Telegram API works" \
  || bad "Cannot reach api.telegram.org" "Check Wi-Fi / DNS as above"
import requests; requests.get("https://api.telegram.org", timeout=15)
EOF

echo "── Secrets ─────────────────────────────────────────────"
if [ -f .env ]; then
  grep -q "TELEGRAM_BOT_TOKEN=..*" .env && ok ".env has bot token" \
    || bad ".env token looks empty" "Edit .env, paste the token from @BotFather"
  grep -q "TELEGRAM_CHAT_ID=..*" .env && ok ".env has chat id" \
    || bad ".env chat id looks empty" "See README Part 4 step 3"
else
  bad ".env missing" "cp .env.example .env && nano .env"
fi

echo "── Claude Code ─────────────────────────────────────────"
if command -v claude >/dev/null; then
  ok "claude CLI: $(claude --version 2>/dev/null | head -1)"
  AUTH_OUT="$(claude -p "Reply with exactly: OK" --model haiku --max-turns 1 2>&1)"
  case "$AUTH_OUT" in
    *OK*) ok "claude auth works (test prompt answered)" ;;
    *) bad "claude runs but the test prompt FAILED — see message below" \
"$(echo "$AUTH_OUT" | head -3 | tr '\n' ' ') — if it mentions login/auth: run 'claude' interactively and log in with your Claude account on THIS machine. If it mentions invalid model: run 'claude update'." ;;
  esac
  [ -n "$ANTHROPIC_API_KEY" ] && bad "ANTHROPIC_API_KEY is set — you would be BILLED API usage" \
      "unset ANTHROPIC_API_KEY and remove it from ~/.bashrc; use 'claude' login with your Pro account" \
      || ok "No API key set (subscription auth — ₹0/month path)"
else
  bad "claude CLI missing" "npm install -g @anthropic-ai/claude-code ; needs: apt install -y nodejs npm"
fi

echo "── Data files ──────────────────────────────────────────"
[ -f data/universe_india.csv ] && ok "India universe present" \
  || bad "India universe missing" "python3 scripts/fetch_universe.py"
[ -f data/universe_us.csv ] && ok "US universe present" \
  || bad "US universe missing" "python3 scripts/fetch_universe.py"

echo "── News feeds (sentiment layer) ────────────────────────"
python3 - <<'PY' 2>/dev/null && ok "news feeds reachable" || bad "news feeds returned ZERO headlines" \
"Sentiment layer is blind. Check internet/DNS; feeds are listed in config.yaml under news_feeds."
import sys, yaml, requests, feedparser
cfg = yaml.safe_load(open("config.yaml"))
H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
total = 0
for f in cfg["news_feeds"]:
    try:
        r = requests.get(f, headers=H, timeout=20)
        n = len(feedparser.parse(r.content).entries)
        total += n
        print(f"    {f.split('/')[2][:32]:34} {n:>3} entries")
    except Exception as e:
        print(f"    {f.split('/')[2][:32]:34} FAILED {e}")
sys.exit(0 if total else 1)
PY

echo "── Portfolio ledger ────────────────────────────────────"
if [ -f data/portfolio.db ]; then
  N=$(python3 -c "import sqlite3;print(sqlite3.connect('data/portfolio.db').execute('SELECT COUNT(*) FROM txns').fetchone()[0])" 2>/dev/null || echo "?")
  ok "portfolio ledger present ($N transactions)"
else
  echo "  ℹ️  No portfolio registered yet — message the bot: /help"
fi

echo "── Scheduler (check from TERMUX side, not Ubuntu) ─────"
echo "  ℹ️  cron runs in Termux, not in here. In Termux run: crontab -l"
echo "     and ensure 'crond' is running (pgrep crond). See README Part 5."

echo "────────────────────────────────────────────────────────"
echo "RESULT: $PASS passed, $FAIL failed."
[ $FAIL -eq 0 ] && echo "All green — run: bash scripts/run_daily.sh" \
  || echo "Fix the ❌ items top-to-bottom, then re-run doctor."
