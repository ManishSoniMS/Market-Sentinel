#!/usr/bin/env bash
# ============================================================
# A/B check: the OLD pipeline (a previous commit, in its own git worktree and
# its own out/ and data/) against the NEW one (this working tree, copied),
# on the same day, with --force. Compares the DETERMINISTIC parts only:
# screener scores and shortlist, regimes, then (task 12) the earnings scan's
# reporters, lifecycle dossier values on a cold cache (which also times the
# sequential build against the pooled one) and the value screen. LLM
# output differs between any two runs, so it is tracked over a week instead
# (see docs/operations.md, "Resource use").
#
#   bash scripts/ab_check.sh [OLD_REF]      # default: HEAD
#
# Nothing here touches your out/ or data/: both trees run in a temp folder
# that is removed at the end. It downloads prices three times (old, new
# backfill, new incremental), so run it on Wi-Fi.
# ============================================================
set -uo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
[ -f .venv/bin/activate ] && source .venv/bin/activate
OLD_REF="${1:-HEAD}"
# measure real fetches: the freshness window would serve the second screener
# run entirely from the store and hide what an incremental fetch costs
export MS_PRICE_FRESH_S=0
TMP="$(mktemp -d)"
trap 'git worktree remove --force "$TMP/old" >/dev/null 2>&1; rm -rf "$TMP"' EXIT

echo "[ab] old = $OLD_REF (worktree), new = working tree (copy)"
git worktree add --detach "$TMP/old" "$OLD_REF" >/dev/null 2>&1 \
  || { echo "[ab] cannot create a worktree for $OLD_REF"; exit 1; }
mkdir -p "$TMP/new"
cp -R scripts config.yaml calendar "$TMP/new/"
for t in old new; do
  mkdir -p "$TMP/$t/data" "$TMP/$t/out"
  cp data/universe_*.csv data/*holidays*.csv "$TMP/$t/data/" 2>/dev/null
  # an old ref from before calendar/ existed reads the NSE list from data/
  cp calendar/*.csv "$TMP/$t/data/" 2>/dev/null
  # personal overrides apply to both sides equally (gitignored, may be absent)
  [ -f config.local.yaml ] && cp config.local.yaml "$TMP/$t/"
done

secs() { local t0; t0=$(date +%s); "$@" >"$TMP/last.log" 2>&1; echo $(( $(date +%s) - t0 )); }

echo "[ab] OLD screener (full year, both markets)..."
S_OLD=$(cd "$TMP/old" && secs python3 scripts/screener.py --force)
echo "[ab] NEW screener, first run (backfills data/prices.db)..."
S_NEW1=$(cd "$TMP/new" && secs python3 scripts/screener.py --force)
cp "$TMP/new/out/shortlist.json" "$TMP/new_first.json"
cp "$TMP/new/out/market_context.json" "$TMP/new_first_ctx.json"
echo "[ab] NEW screener, second run (incremental)..."
S_NEW2=$(cd "$TMP/new" && secs python3 scripts/screener.py --force)
grep "prices:" "$TMP/last.log" | tail -1
echo "[ab] NEW screener, India only (the morning run)..."
S_NEW3=$(cd "$TMP/new" && secs python3 scripts/screener.py --force --markets india)
grep "prices:" "$TMP/last.log" | tail -1
echo "[ab] NEW screener, US only (the evening run)..."
S_NEW4=$(cd "$TMP/new" && secs python3 scripts/screener.py --force --markets us)
grep "prices:" "$TMP/last.log" | tail -1

echo
echo "wall time (s): old=$S_OLD  new_backfill=$S_NEW1  new_incremental=$S_NEW2  new_india_only=$S_NEW3  new_us_only=$S_NEW4"
echo
OLD="$TMP/old/out" NEW1="$TMP/new_first.json" NEW1CTX="$TMP/new_first_ctx.json" \
NEW2="$TMP/new/out" python3 - <<'PY'
import json, os, sys
old_sl = json.load(open(os.path.join(os.environ["OLD"], "shortlist.json")))
old_cx = json.load(open(os.path.join(os.environ["OLD"], "market_context.json")))
new1 = json.load(open(os.environ["NEW1"]))
new1cx = json.load(open(os.environ["NEW1CTX"]))
new2 = json.load(open(os.path.join(os.environ["NEW2"], "shortlist.json")))
new2cx = json.load(open(os.path.join(os.environ["NEW2"], "market_context.json")))
bad = 0

def cmp(label, a, b, tol=0.001):
    """shortlist membership must match exactly; metrics within tolerance."""
    global bad
    for m in ("india", "us"):
        if m not in b.get("markets", ["india", "us"]):
            continue
        ta = {r["ticker"]: r for r in a.get(m, [])}
        tb = {r["ticker"]: r for r in b.get(m, [])}
        only_a, only_b = sorted(set(ta) - set(tb)), sorted(set(tb) - set(ta))
        worst, wk = 0.0, ""
        for t in set(ta) & set(tb):
            for k, v in ta[t].items():
                w = tb[t].get(k)
                if isinstance(v, (int, float)) and isinstance(w, (int, float)):
                    d = abs(v - w) / max(abs(v), 1e-9) if abs(v) > 1 else abs(v - w)
                    if d > worst:
                        worst, wk = d, f"{t}.{k}"
        ok = not only_a and not only_b and worst <= max(tol, 0.01)
        bad += 0 if ok else 1
        print(f"  {label} {m:<5}: shortlist {len(ta)} vs {len(tb)} names, "
              f"only-old={only_a[:5]} only-new={only_b[:5]}, "
              f"max metric diff {worst:.4%} ({wk or '-'})  "
              f"{'OK' if ok else 'DIFFERS'}")

def regimes(label, a, b):
    global bad
    for m in ("india", "us"):
        sa = (a.get("regimes") or {}).get(m, {}).get("state")
        sb = (b.get("regimes") or {}).get(m, {}).get("state")
        ok = sa == sb
        bad += 0 if ok else 1
        print(f"  {label} regime {m:<5}: old={sa} new={sb}  "
              f"{'OK' if ok else 'DIFFERS'}")

print("deterministic comparison (old vs new, same day):")
cmp("backfill   ", old_sl, new1)
regimes("backfill   ", old_cx, new1cx)
cmp("incremental", old_sl, new2)
regimes("incremental", old_cx, new2cx)
print("RESULT (screener):", "no unexplained difference" if not bad else
      f"{bad} difference(s) - read the lines above before keeping the cache")
sys.exit(1 if bad else 0)
PY
RC_SCREEN=$?

# ---- downstream deterministic outputs (task 12): earnings scan, lifecycle
#      dossiers (cold cache: this also times the sequential build against the
#      pooled one) and the value screen, each tree on its own shortlist.
echo
# production behaviour from here on: stages share the screener's fresh rows
unset MS_PRICE_FRESH_S
for t in old new; do
  (cd "$TMP/$t" && rm -f out/lifecycle_cache.json out/lifecycle.json)
done
E_OLD=$(cd "$TMP/old" && secs python3 scripts/earnings.py scan)
E_NEW=$(cd "$TMP/new" && secs python3 scripts/earnings.py scan)
L_OLD=$(cd "$TMP/old" && secs python3 scripts/lifecycle.py build)
L_NEW=$(cd "$TMP/new" && secs python3 scripts/lifecycle.py build)
V_OLD=$(cd "$TMP/old" && secs python3 scripts/value.py)
V_NEW=$(cd "$TMP/new" && secs python3 scripts/value.py)
echo "wall time (s): earnings old=$E_OLD new=$E_NEW | lifecycle build old=$L_OLD new=$L_NEW | value old=$V_OLD new=$V_NEW"
OLD="$TMP/old/out" NEW="$TMP/new/out" python3 - <<'PY'
import json, os, sys
def j(side, name):
    try:
        return json.load(open(os.path.join(os.environ[side], name)))
    except Exception:
        return None
bad = 0
def say(ok, text):
    global bad
    bad += 0 if ok else 1
    print(f"  {text}  {'OK' if ok else 'DIFFERS'}")

eo, en = j("OLD", "earnings.json") or {}, j("NEW", "earnings.json") or {}
ro = sorted(r.get("ticker") for r in eo.get("reporters") or [])
rn = sorted(r.get("ticker") for r in en.get("reporters") or [])
say(ro == rn, f"earnings reporters: old={ro[:6]} new={rn[:6]}")

lo = (j("OLD", "lifecycle.json") or {}).get("assets") or {}
ln = (j("NEW", "lifecycle.json") or {}).get("assets") or {}
say(list(lo) == list(ln), f"lifecycle assets: {len(lo)} vs {len(ln)}, same order")
diff = []
for t in set(lo) & set(ln):
    a, b = lo[t], ln[t]
    if (a.get("durability") or {}).get("score") != (b.get("durability") or {}).get("score"):
        diff.append(f"{t}.durability")
    if len(a.get("flags") or []) != len(b.get("flags") or []):
        diff.append(f"{t}.flags")
    pa, pb = (a.get("present") or {}).get("pe"), (b.get("present") or {}).get("pe")
    if (pa is None) != (pb is None) or (pa and abs(pa - pb) > abs(pa) * 0.01):
        diff.append(f"{t}.pe")
say(not diff, f"lifecycle values (durability, flags, PE within 1%): {diff[:6]}")

vo = [c.get("ticker") for c in (j("OLD", "value.json") or {}).get("candidates") or []]
vn = [c.get("ticker") for c in (j("NEW", "value.json") or {}).get("candidates") or []]
say(vo == vn, f"value candidates: old={vo[:6]} new={vn[:6]}")
print("RESULT (downstream):", "no unexplained difference" if not bad else
      f"{bad} difference(s) - read the lines above")
sys.exit(1 if bad else 0)
PY
RC_DOWN=$?
[ "$RC_SCREEN" -eq 0 ] && [ "$RC_DOWN" -eq 0 ]
